ALTER TABLE runs ADD COLUMN attempt INTEGER NOT NULL DEFAULT 1;
UPDATE runs SET attempt=(SELECT COUNT(*) FROM runs previous WHERE previous.issue=runs.issue AND previous.rowid<=runs.rowid);
CREATE UNIQUE INDEX issue_attempt ON runs(issue,attempt);
ALTER TABLE alternatives ADD COLUMN position INTEGER NOT NULL DEFAULT 0;
UPDATE alternatives SET position=rowid;
