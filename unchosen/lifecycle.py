"""Issue metadata, dependencies and human interventions."""
from . import leases
from .database import save_event

STATUSES = ("Backlog", "Ready", "In progress", "Blocked", "In review", "Done", "Cancelled")
PRIORITIES = ("Low", "Normal", "High", "Urgent")


def blockers(db, issue):
    return [dict(row) for row in db.execute("""
        SELECT i.id, i.status, p.code || '-' || i.number AS key
        FROM dependencies d JOIN issues i ON i.id=d.blocker JOIN projects p ON i.project_id=p.id
        WHERE d.issue=? ORDER BY i.id""", (issue,))]


def unresolved(db, issue):
    return db.execute("""SELECT 1 FROM dependencies d JOIN issues i ON i.id=d.blocker
                         WHERE d.issue=? AND i.status<>'Done' LIMIT 1""", (issue,)).fetchone() is not None


def cycle(db, issue, blocker):
    return db.execute("""
        WITH RECURSIVE upstream(id) AS (
            SELECT ? UNION SELECT d.blocker FROM dependencies d JOIN upstream u ON u.id=d.issue
        ) SELECT 1 FROM upstream WHERE id=?""", (blocker, issue)).fetchone() is not None


def refresh_dependents(db, blocker):
    for row in db.execute("SELECT issue FROM dependencies WHERE blocker=?", (blocker,)).fetchall():
        issue = row["issue"]
        if not unresolved(db, issue):
            db.execute("""UPDATE issues SET status=CASE WHEN EXISTS
                          (SELECT 1 FROM runs WHERE issue=? AND ended IS NULL)
                          THEN 'In progress' ELSE 'Ready' END,version=version+1
                          WHERE id=? AND status='Blocked' AND blocked_reason IS NULL""", (issue, issue))


def change(db, issue, run, actor, reason, **details):
    return save_event(db, issue, run, "issue_change", actor, leases.now(), dict(reason=reason, **details))
