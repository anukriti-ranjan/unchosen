"""Workspace membership and project authorization shared by all transports."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Access:
    workspace_id: int
    role: str
    projects: frozenset[int]

    @property
    def admin(self):
        return self.role in ("owner", "admin")


def resolve(db, workspace_id, actor, human, trusted):
    kind = "human" if human else "agent"
    args = (workspace_id, actor, kind)
    membership = db.execute(
        "SELECT role FROM memberships WHERE workspace_id=? AND actor=? AND kind=?", args
    ).fetchone()
    if membership:
        role = membership["role"]
    elif trusted and workspace_id == 1:
        role = "owner" if human else "agent"
    else:
        return None
    if role in ("owner", "admin") or not membership:
        rows = db.execute("SELECT id FROM projects WHERE workspace_id=?", (workspace_id,))
    else:
        rows = db.execute("""SELECT project_id AS id FROM project_grants
                             WHERE workspace_id=? AND actor=? AND kind=?""", args)
    return Access(workspace_id, role, frozenset(row["id"] for row in rows))


def bootstrap_owner(db, actor):
    with db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM memberships WHERE workspace_id=1 AND role='owner'").fetchone():
            if not actor or len(actor) > 80:
                raise SystemExit("Set UNCHOSEN_OWNER to the initial verified human identity")
            db.execute("INSERT INTO memberships VALUES (1,?,'human','owner')", (actor,))


def visible_state(db, actor, trusted):
    """Only signal changes to workspaces and projects visible to this reviewer."""
    result = []
    with db:
        db.execute("BEGIN")
        for row in db.execute("SELECT id FROM workspaces ORDER BY id"):
            scope = resolve(db, row["id"], actor, True, trusted)
            if not scope:
                continue
            result.append(scope)
            for project in sorted(scope.projects):
                # A claim can leave the project's maximum attempt and issue count unchanged.
                # Every issue write records a new audit ID in the same transaction.
                latest = db.execute("""SELECT MAX(id) AS latest FROM audit_log
                                       WHERE workspace_id=? AND project_id=?""",
                                    (scope.workspace_id, project)).fetchone()
                result.append(latest["latest"])
                result.append(tuple(g["actor"] for g in db.execute("""
                    SELECT actor FROM project_grants WHERE project_id=? AND kind='agent' ORDER BY actor
                """, (project,))))
    return result
