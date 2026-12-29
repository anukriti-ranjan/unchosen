"""Compare a disposable database, its pg_restore copy and a SQLite round trip."""
import os
import tempfile
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

from unchosen import database, transfer
from unchosen.service import execute


def check():
    source = urlsplit(os.environ["UNCHOSEN_TEST_POSTGRES"])
    if source.hostname != "127.0.0.1" or source.path != "/unchosen_test":
        raise RuntimeError("Use the disposable local test cluster from the verification workflow")
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory)
        snapshot = path / "transfer.json"
        with patch.dict(os.environ, {"DATABASE_URL": source.geturl()}):
            original = execute("get_issue", {"issue": 1}, "Reviewer", True)
            transfer.export_data(snapshot)
        with patch.dict(os.environ, {"DATABASE_URL": source._replace(path="/restored").geturl()}):
            restored = execute("get_issue", {"issue": 1}, "Reviewer", True)
            if restored != original:
                raise AssertionError("PostgreSQL restore changed the issue")
        with patch.dict(os.environ, {"DATABASE_URL": ""}), patch.object(database, "DB", path / "copy.db"):
            database.setup()
            transfer.import_data(snapshot)
            if execute("get_issue", {"issue": 1}, "Reviewer", True) != original:
                raise AssertionError("SQLite transfer changed the issue")
            transfer.export_data(path / "return.json")
        with patch.dict(os.environ, {"DATABASE_URL": source._replace(path="/transferred").geturl()}):
            database.setup()
            transfer.import_data(path / "return.json")
            if execute("get_issue", {"issue": 1}, "Reviewer", True) != original:
                raise AssertionError("Return transfer changed the issue")
            new = execute("create_issue", {"title": "New", "description": "Check sequence"}, "Reviewer", True)
            if new["issue"] <= original["id"]:
                raise AssertionError("Imported IDs were reused")


if __name__ == "__main__":
    check()
