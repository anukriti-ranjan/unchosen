CREATE TABLE idempotency (
    workspace_id INTEGER NOT NULL REFERENCES workspaces(id),
    actor TEXT NOT NULL,
    kind TEXT NOT NULL,
    request_key TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    response TEXT NOT NULL,
    created TEXT NOT NULL,
    PRIMARY KEY (workspace_id, actor, kind, request_key)
);
