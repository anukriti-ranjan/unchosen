CREATE TABLE workspaces (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL
);
INSERT INTO workspaces(id, name) VALUES (1, 'Local workspace');

CREATE TABLE scoped_projects (
    id INTEGER PRIMARY KEY,
    workspace_id INTEGER NOT NULL REFERENCES workspaces(id),
    name TEXT NOT NULL COLLATE NOCASE,
    code TEXT NOT NULL COLLATE NOCASE,
    description TEXT NOT NULL DEFAULT '',
    UNIQUE (workspace_id, name),
    UNIQUE (workspace_id, code),
    UNIQUE (workspace_id, id)
);
INSERT INTO scoped_projects SELECT id, 1, name, code, description FROM projects;
DROP TABLE projects;
ALTER TABLE scoped_projects RENAME TO projects;

CREATE TABLE memberships (
    workspace_id INTEGER NOT NULL REFERENCES workspaces(id),
    actor TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('human','agent')),
    role TEXT NOT NULL CHECK (role IN ('owner','admin','reviewer','contributor','viewer','agent')),
    PRIMARY KEY (workspace_id, actor, kind)
);
CREATE TABLE project_grants (
    workspace_id INTEGER NOT NULL,
    actor TEXT NOT NULL,
    kind TEXT NOT NULL,
    project_id INTEGER NOT NULL,
    FOREIGN KEY (workspace_id, actor, kind) REFERENCES memberships(workspace_id,actor,kind) ON DELETE CASCADE,
    FOREIGN KEY (workspace_id, project_id) REFERENCES projects(workspace_id,id),
    PRIMARY KEY (workspace_id, actor, kind, project_id)
);
