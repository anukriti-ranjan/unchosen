CREATE TABLE projects (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL COLLATE NOCASE UNIQUE,
    code TEXT NOT NULL COLLATE NOCASE UNIQUE,
    description TEXT NOT NULL DEFAULT ''
);
INSERT INTO projects(id, name, code) VALUES (1, 'Unchosen', 'UNC');

CREATE TABLE issues_v2 (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id),
    number INTEGER NOT NULL CHECK (number > 0),
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'Ready',
    outcome TEXT,
    follow_up TEXT,
    UNIQUE (project_id, number)
);
INSERT INTO issues_v2 (id, project_id, number, title, description, status, outcome, follow_up)
    SELECT id, 1, id, title, description, status, outcome, follow_up FROM issues;
DROP TABLE issues;
ALTER TABLE issues_v2 RENAME TO issues;
CREATE INDEX issues_by_project ON issues(project_id, id);
