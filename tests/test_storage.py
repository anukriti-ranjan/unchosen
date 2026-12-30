"""Database parity and recovery checks. PostgreSQL requires a dedicated empty test database."""
import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from unchosen import database, transfer
from unchosen.service import execute, Problem


class Storage(unittest.TestCase):
    def exercise_backend(self):
        database.setup()
        database.setup()
        issue = execute("create_issue", dict(title="Storage check", description="Test"), "Reviewer", True)["issue"]

        def claim(agent):
            try:
                return execute("claim_issue", {"issue": issue}, agent)
            except Problem as error:
                return error.status

        with ThreadPoolExecutor(2) as pool:
            claims = list(pool.map(claim, ["One", "Two"]))
        self.assertEqual(claims.count(409), 1)
        actor = "One" if claims[0] != 409 else "Two"
        run = claims[0 if actor == "One" else 1]["run"]
        scope = dict(issue=issue, run=run)
        plan = execute("record_plan", dict(scope, selected="A", rationale="Test", previous=None), actor)["id"]
        choice = execute("record_decision", dict(scope, plan=plan, title="Design", selected="B",
                                                  alternatives=[dict(label="C", retrospective=False),
                                                                dict(label="D", retrospective=True)],
                                                  rationale="Test", review_required=True), actor)["id"]
        execute("review", dict(issue=issue, decision=choice, verdict="Approved", reason="Verified"), "Reviewer", True)
        execute("release_issue", dict(scope, follow_up="Check the result"), actor)
        next_run = claim("Next")["run"]
        execute("add_evidence", dict(issue=issue, run=next_run, decision=choice, summary="Result"), "Next")
        execute("complete_issue", dict(issue=issue, run=next_run, outcome="Done", follow_up="None"), "Next")
        state = execute("get_issue", {"issue": issue}, "Reviewer", True)
        self.assertEqual(state["status"], "Done")
        self.assertEqual([run["attempt"] for run in state["runs"]], [1, 2])
        self.assertEqual(state["records"][2]["verdict"], "Approved")
        self.assertEqual([a["retrospective"] for a in state["records"][1]["alternatives"]], [None, False, True])
        return state

    def test_sqlite_backup_restore(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {}, clear=True):
            path = Path(directory)
            with patch.object(database, "DB", path / "original.db"):
                original = self.exercise_backend()
                with closing(database.connect()) as source, closing(sqlite3.connect(path / "copy.db")) as backup:
                    source.backup(backup)
                    self.assertEqual(backup.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                transfer.export_data(path / "transfer.json")
            with patch.object(database, "DB", path / "fresh.db"):
                database.setup()
                transfer.import_data(path / "transfer.json")
                self.assertEqual(original, execute("get_issue", {"issue": original["id"]}, "Reviewer", True))
                with self.assertRaises(ValueError):
                    transfer.import_data(path / "transfer.json")
            with patch.object(database, "DB", path / "copy.db"):
                restored = execute("get_issue", {"issue": original["id"]}, "Reviewer", True)
                self.assertEqual(original, restored)

    @unittest.skipUnless(os.getenv("UNCHOSEN_TEST_POSTGRES"), "No PostgreSQL test database configured")
    def test_postgres(self):
        with patch.dict(os.environ, {"DATABASE_URL": os.environ["UNCHOSEN_TEST_POSTGRES"]}):
            self.exercise_backend()
