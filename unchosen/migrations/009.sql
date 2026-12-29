CREATE TABLE audit_log (
    id INTEGER PRIMARY KEY,
    workspace_id INTEGER NOT NULL REFERENCES workspaces(id),
    project_id INTEGER REFERENCES projects(id),
    issue INTEGER REFERENCES issues(id),
    actor TEXT NOT NULL,
    kind TEXT NOT NULL,
    action TEXT NOT NULL,
    target TEXT,
    created TEXT NOT NULL,
    request_id TEXT NOT NULL
);
CREATE INDEX audit_by_issue ON audit_log(issue,id);
CREATE INDEX audit_by_workspace ON audit_log(workspace_id,id);
