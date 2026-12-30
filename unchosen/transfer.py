"""Offline, whole-deployment transfer between SQLite and PostgreSQL."""
import argparse
import json
import os
from contextlib import closing
from pathlib import Path

from . import database

TABLES = (
    "workspaces", "projects", "memberships", "project_grants", "issues", "runs", "events",
    "plans", "decisions", "alternatives", "reviews", "evidence", "resolutions", "issue_changes", "dependencies", "audit_log",
)
GENERATED = ("workspaces", "projects", "issues", "events", "audit_log")


def export_data(path):
    with closing(database.connect()) as db, db:
        db.execute("BEGIN")
        tables = {table: [dict(row) for row in db.execute(f"SELECT * FROM {table}")] for table in TABLES}
    with open(path, "x", opener=lambda name, flags: os.open(name, flags, 0o600)) as output:
        json.dump({"schema": 11, "tables": tables}, output)


def import_data(path):
    data = Path(path).read_text()
    snapshot = json.loads(data)
    if snapshot.get("schema") not in (9, 10, 11) or set(snapshot.get("tables", {})) != set(TABLES):
        raise ValueError("Invalid transfer format")
    with closing(database.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        for table in (*TABLES, "credentials", "idempotency"):
            count = db.execute(f"SELECT COUNT(*) AS total FROM {table}").fetchone()["total"]
            if count != (1 if table in ("workspaces", "projects") else 0):
                raise ValueError("Import requires a fresh, empty destination")
        db.execute("DELETE FROM projects")
        db.execute("DELETE FROM workspaces")
        for table in TABLES:
            columns = [column[0] for column in db.execute(f"SELECT * FROM {table} WHERE 1=0").description]
            fields = ", ".join(columns)
            values = ", ".join("?" for _ in columns)
            rows = snapshot["tables"][table]
            if table in ("plans", "decisions"):
                rows = sorted(rows, key=lambda item: item["id"])
            for row in rows:
                if snapshot["schema"] == 9 and table in ("alternatives", "evidence"):
                    row["dimensions" if table == "alternatives" else "details"] = None
                if snapshot["schema"] < 11 and table == "alternatives" and row["retrospective"] == 0:
                    row["retrospective"] = None
                if set(row) != set(columns):
                    raise ValueError(f"Invalid columns for {table}")
                db.execute(f"INSERT INTO {table} ({fields}) VALUES ({values})", tuple(row[field] for field in columns))
            if table in GENERATED and os.getenv("DATABASE_URL"):
                db.execute(f"""SELECT setval(pg_get_serial_sequence('{table}', 'id'),
                    COALESCE(MAX(id),1), COUNT(*)>0) FROM {table}""")


def main():
    parser = argparse.ArgumentParser(description="Transfer a complete Unchosen deployment without agent tokens.")
    parser.add_argument("action", choices=("export", "import"))
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    database.setup()
    if args.action == "export":
        export_data(args.path)
    else:
        import_data(args.path)


if __name__ == "__main__":
    main()
