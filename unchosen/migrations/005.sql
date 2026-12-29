CREATE TABLE credentials (
    id INTEGER PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    actor TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'agent' CHECK(kind = 'agent'),
    digest BLOB UNIQUE NOT NULL,
    created TEXT NOT NULL,
    expires_at TEXT,
    revoked_at TEXT,
    FOREIGN KEY (workspace_id, actor, kind) REFERENCES memberships(workspace_id, actor, kind)
);
