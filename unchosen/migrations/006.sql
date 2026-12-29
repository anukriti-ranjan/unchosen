ALTER TABLE issues ADD COLUMN priority TEXT NOT NULL DEFAULT 'Normal';
ALTER TABLE issues ADD COLUMN assignee TEXT;
ALTER TABLE issues ADD COLUMN acceptance_criteria TEXT NOT NULL DEFAULT '';
ALTER TABLE issues ADD COLUMN version INTEGER NOT NULL DEFAULT 1;
ALTER TABLE issues ADD COLUMN blocked_reason TEXT;
CREATE TABLE dependencies (
    issue INTEGER NOT NULL REFERENCES issues(id),
    blocker INTEGER NOT NULL REFERENCES issues(id),
    PRIMARY KEY (issue,blocker),
    CHECK (issue<>blocker)
);
CREATE INDEX dependency_targets ON dependencies(blocker);
CREATE TABLE issue_changes (
    id INTEGER PRIMARY KEY REFERENCES events(id),
    details TEXT NOT NULL
);
