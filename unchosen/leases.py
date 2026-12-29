"""Lease timing and transactional recovery for abandoned runs."""
from datetime import datetime, timedelta, timezone

from .database import save_event, audit
from uuid import uuid4

LEASE_SECONDS = 300


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def deadline(timestamp):
    return (datetime.fromisoformat(timestamp) + timedelta(seconds=LEASE_SECONDS)).isoformat()


def expire_due(db):
    """Use a short write transaction only if a lease is due."""
    timestamp = now()
    due = "ended IS NULL AND lease_expires_at <= ?"
    if not db.execute(f"SELECT 1 FROM runs WHERE {due} LIMIT 1", (timestamp,)).fetchone():
        return False
    with db:
        db.execute("BEGIN IMMEDIATE")
        runs = db.execute(f"SELECT * FROM runs WHERE {due}", (timestamp,)).fetchall()
        for run in runs:
            db.execute("UPDATE runs SET ended=?,end_reason='expired' WHERE id=?", (timestamp, run["id"]))
            db.execute("""UPDATE issues SET status=CASE WHEN status='Blocked' THEN 'Blocked' ELSE 'Ready' END,
                          version=version+1 WHERE id=?""", (run["issue"],))
            project = db.execute("""SELECT i.project_id,p.workspace_id FROM issues i
                                    JOIN projects p ON p.id=i.project_id WHERE i.id=?""", (run["issue"],)).fetchone()
            audit(db, project["workspace_id"], project["project_id"], run["issue"], "Unchosen", "system",
                  "expire_run", run["id"], timestamp, uuid4().hex)
            save_event(db, run["issue"], run["id"], "expire_run", "Unchosen", timestamp,
                       {"follow_up": "Lease expired. Check the latest plan, evidence and open reviews before resuming."})
        return bool(runs)
