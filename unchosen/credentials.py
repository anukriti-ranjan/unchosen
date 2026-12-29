"""Local HTTP agent credentials. Only the issuing response contains the secret."""
import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

from . import leases


@dataclass(frozen=True, repr=False)
class Credential:
    digest: bytes

    @classmethod
    def from_token(cls, token):
        return cls(hashlib.sha256(token.encode()).digest())

    def identity(self, db):
        row = db.execute("""SELECT workspace_id, actor FROM credentials
            WHERE digest=? AND revoked_at IS NULL AND (expires_at IS NULL OR expires_at>?)""",
            (self.digest, leases.now())).fetchone()
        if not row:
            return None
        return row["workspace_id"], row["actor"]


def issue(db, workspace_id, actor, lifetime_days):
    created = leases.now()
    expires = None
    if lifetime_days:
        expires = (datetime.fromisoformat(created) + timedelta(days=lifetime_days)).isoformat()
    token = secrets.token_urlsafe(32)
    credential = Credential.from_token(token)
    key = db.execute("""INSERT INTO credentials(workspace_id,actor,digest,created,expires_at)
                        VALUES (?,?,?,?,?) RETURNING id""", (workspace_id, actor, credential.digest, created, expires)).fetchone()["id"]
    return dict(id=key, actor=actor, workspace_id=workspace_id, token=token, expires_at=expires)


def listing(db, workspace_id):
    return [dict(row) for row in db.execute("""
        SELECT id, actor, created, expires_at, revoked_at FROM credentials
        WHERE workspace_id=? ORDER BY id DESC""", (workspace_id,))]
