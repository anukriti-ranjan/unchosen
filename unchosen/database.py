"""SQLite storage and migration of the original issue journal."""
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA = (ROOT / ".unchosen" if (ROOT / "pyproject.toml").exists()
                else Path.home() / ".local/share/unchosen")
DATA = Path(os.environ.get("UNCHOSEN_DATA", DEFAULT_DATA)).expanduser()
DB = DATA / "tracker.sqlite3"


def connect():
    if os.getenv("DATABASE_URL"):
        from .postgres import connect as postgres_connect
        return postgres_connect(os.environ["DATABASE_URL"])
    db = sqlite3.connect(DB, timeout=5)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def save_event(db, issue, run, kind, actor, created, body, event_id=None):
    if event_id is None:
        event = db.execute(
            "INSERT INTO events(issue,run,kind,actor,created) VALUES (?,?,?,?,?) RETURNING id",
            (issue, run, kind, actor, created)
        ).fetchone()["id"]
    else:
        event = event_id
        db.execute("INSERT INTO events VALUES (?,?,?,?,?,?)", (event, issue, run, kind, actor, created))
    if kind == "record_plan":
        db.execute("INSERT INTO plans VALUES (?,?,?,?)",
                   (event, body["revision"], body["previous"], body["rationale"]))
    elif kind == "record_decision":
        db.execute("INSERT INTO decisions VALUES (?,?,?,?,?,?,?,?,?)",
                   (event, body["plan"], body["title"], body.get("context"), body["rationale"],
                    body.get("origin"), body.get("impact"), int(body["review_required"]), body.get("supersedes")))
    elif kind == "review":
        db.execute("INSERT INTO reviews VALUES (?,?,?,?)",
                   (event, body["decision"], body["verdict"], body["reason"]))
    elif kind == "add_evidence":
        details = {k: body[k] for k in ("test_results", "commit", "artifact", "alternative_id") if k in body}
        values = (event, body.get("decision"), body["summary"], body.get("uri"))
        if event_id is not None:
            db.execute("INSERT INTO evidence VALUES (?,?,?,?)", values)
        else:
            db.execute("INSERT INTO evidence VALUES (?,?,?,?,?)", (*values, json.dumps(details) if details else None))
    elif kind == "issue_change":
        db.execute("INSERT INTO issue_changes VALUES (?,?)", (event, json.dumps(body)))
    elif kind in ("release_issue", "complete_issue", "expire_run"):
        db.execute("INSERT INTO resolutions VALUES (?,?,?)",
                   (event, body.get("outcome"), body["follow_up"]))
        if "decision_disclosure" in body:
            db.execute("INSERT INTO issue_changes VALUES (?,?)",
                       (event, json.dumps({"decision_disclosure": body["decision_disclosure"]})))
    else:
        raise ValueError(f"Unknown record type {kind}")
    if kind in ("record_plan", "record_decision"):
        options = body["alternatives"]
        if "selected" in body:
            options = [{"label": body["selected"], "disposition": "selected"}, *options]
        for index, option in enumerate(options):
            timing = option.get("retrospective")
            values = (
                event, option.get("id", str(index)), option["label"], option.get("description"),
                option.get("trade_offs"), option.get("disposition", "discarded"),
                option.get("reason"))
            if event_id is not None:
                db.execute("INSERT INTO alternatives VALUES (?,?,?,?,?,?,?,?)", (*values, int(bool(timing))))
            else:
                dimensions = option.get("dimensions")
                db.execute("""INSERT INTO alternatives
                    (record,id,label,description,trade_offs,disposition,reason,position,dimensions,retrospective)
                    VALUES (?,?,?,?,?,?,?,?,?,?)""",
                           (*values, index, json.dumps(dimensions) if dimensions else None,
                            None if timing is None else int(timing)))
    return event


def migrate(db, version):
    schema = Path(__file__).with_name("migrations").joinpath(f"{version:03}.sql").read_text()
    for statement in schema.split(";"):
        if statement.strip():
            db.execute(statement)
    db.execute(f"PRAGMA user_version = {version}")


def setup():
    if os.getenv("DATABASE_URL"):
        from .postgres import setup as postgres_setup
        return postgres_setup(os.environ["DATABASE_URL"])
    DB.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(connect()) as db, db:
        db.execute("PRAGMA journal_mode = WAL")
        # Rebuilding issues requires preserving references from runs and events.
        db.execute("PRAGMA foreign_keys = OFF")
        db.execute("BEGIN IMMEDIATE")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version == 11:
            return
        if version not in range(11):
            raise RuntimeError(f"Unsupported database version {version}")
        if version == 0:
            migrate(db, 1)
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='records'").fetchone():
                for row in db.execute("SELECT * FROM records ORDER BY id"):
                    save_event(db, row["issue"], row["run"], row["kind"], row["actor"],
                               row["created"], json.loads(row["body"]), row["id"])
                db.execute("DROP TABLE records")
        if version < 2:
            migrate(db, 2)
        if version < 3:
            migrate(db, 3)
            # Existing active workers receive a full lease from the upgrade time.
            from .leases import deadline, now
            db.execute("UPDATE runs SET lease_expires_at=? WHERE ended IS NULL", (deadline(now()),))
        if version < 4:
            migrate(db, 4)
        if version < 5:
            migrate(db, 5)
        if version < 6:
            migrate(db, 6)
        if version < 7:
            migrate(db, 7)
        if version < 8:
            migrate(db, 8)
        if version < 9:
            migrate(db, 9)
        if version < 10:
            migrate(db, 10)
        migrate(db, 11)
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise RuntimeError("Migration produced invalid references")


def audit(db, workspace_id, project_id, issue, actor, kind, action, target, created, request_id):
    db.execute("""INSERT INTO audit_log(workspace_id,project_id,issue,actor,kind,action,target,created,request_id)
                  VALUES (?,?,?,?,?,?,?,?,?)""",
               (workspace_id, project_id, issue, actor, kind, action, target, created, request_id))


def revision(db):
    if os.getenv("DATABASE_URL"):
        return db.execute("SELECT revision FROM tracker_revision").fetchone()["revision"]
    return db.execute("PRAGMA data_version").fetchone()[0]


def history(db, issue, record_id=None):
    params = (issue, record_id, record_id)
    rows = db.execute("SELECT * FROM events WHERE issue=? AND (CAST(? AS INTEGER) IS NULL OR id=?) ORDER BY id", params)
    records = {row["id"]: dict(row) for row in rows}
    for table in ("plans", "decisions", "reviews", "evidence", "resolutions", "issue_changes"):
        rows = db.execute(f"""SELECT detail.* FROM {table} detail
                             JOIN events e ON e.id=detail.id WHERE e.issue=? AND (CAST(? AS INTEGER) IS NULL OR e.id=?)""", params)
        for row in rows:
            record = records[row["id"]]
            if table == "issue_changes":
                record.update(json.loads(row["details"]))
                continue
            record.update(row)
            if table in ("plans", "decisions"):
                record["alternatives"] = []
            if table == "decisions":
                record["review_required"] = bool(row["review_required"])
            if table == "evidence":
                record.update(json.loads(record.pop("details") or "{}"))
    rows = db.execute("""SELECT a.* FROM alternatives a JOIN events e ON e.id=a.record
                         WHERE e.issue=? AND (CAST(? AS INTEGER) IS NULL OR e.id=?) ORDER BY a.position""", params)
    for row in rows:
        option = dict(row)
        option.pop("position")
        option["dimensions"] = json.loads(option["dimensions"] or "{}")
        record = records[option.pop("record")]
        option["retrospective"] = retrospective_flag(option["retrospective"])
        record["alternatives"].append(option)
        if option["disposition"] == "selected":
            record["selected"] = option["label"]
            record["selected_alternative_id"] = option["id"]
    return list(records.values())


def retrospective_flag(value):
    return None if value is None else bool(value)
