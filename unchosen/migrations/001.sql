CREATE TABLE IF NOT EXISTS issues (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'Ready',
    outcome TEXT,
    follow_up TEXT
);
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    issue INTEGER NOT NULL REFERENCES issues(id),
    agent TEXT NOT NULL,
    started TEXT NOT NULL,
    ended TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS active_run ON runs(issue) WHERE ended IS NULL;

CREATE TABLE events (
    id INTEGER PRIMARY KEY,
    issue INTEGER NOT NULL REFERENCES issues(id),
    run TEXT REFERENCES runs(id),
    kind TEXT NOT NULL,
    actor TEXT NOT NULL,
    created TEXT NOT NULL
);
CREATE INDEX history_by_issue ON events(issue, id);

CREATE TABLE plans (
    id INTEGER PRIMARY KEY REFERENCES events(id),
    revision INTEGER NOT NULL,
    previous INTEGER REFERENCES plans(id),
    rationale TEXT NOT NULL
);
CREATE TABLE decisions (
    id INTEGER PRIMARY KEY REFERENCES events(id),
    plan INTEGER NOT NULL REFERENCES plans(id),
    title TEXT NOT NULL,
    context TEXT,
    rationale TEXT NOT NULL,
    origin TEXT,
    impact TEXT,
    review_required INTEGER NOT NULL CHECK (review_required IN (0,1)),
    supersedes INTEGER REFERENCES decisions(id)
);
CREATE TABLE alternatives (
    record INTEGER NOT NULL REFERENCES events(id),
    id TEXT NOT NULL,
    label TEXT NOT NULL,
    description TEXT,
    trade_offs TEXT,
    disposition TEXT NOT NULL CHECK (disposition IN ('selected','discarded','considered')),
    reason TEXT,
    retrospective INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (record, id)
);
CREATE UNIQUE INDEX one_choice ON alternatives(record) WHERE disposition = 'selected';
CREATE TABLE reviews (
    id INTEGER PRIMARY KEY REFERENCES events(id),
    decision INTEGER NOT NULL REFERENCES decisions(id),
    verdict TEXT NOT NULL,
    reason TEXT NOT NULL
);
CREATE TABLE evidence (
    id INTEGER PRIMARY KEY REFERENCES events(id),
    decision INTEGER REFERENCES decisions(id),
    summary TEXT NOT NULL,
    uri TEXT
);
CREATE TABLE resolutions (
    id INTEGER PRIMARY KEY REFERENCES events(id),
    outcome TEXT,
    follow_up TEXT NOT NULL
);
