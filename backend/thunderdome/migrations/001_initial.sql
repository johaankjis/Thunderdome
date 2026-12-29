CREATE TABLE bugs (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    type TEXT NOT NULL,
    report TEXT
);

CREATE TABLE fights (
    id TEXT PRIMARY KEY,
    bug_id TEXT NOT NULL REFERENCES bugs(id),
    kind TEXT NOT NULL CHECK (kind IN ('official', 'experiment', 'sample')),
    status TEXT NOT NULL CHECK (status IN ('pending', 'running', 'grading', 'finished', 'no_contest')),
    limit_ms INTEGER NOT NULL CHECK (limit_ms >= 0),
    created_at TEXT NOT NULL,
    started_at TEXT,
    ended_at TEXT,
    scoring_version INTEGER,
    decision TEXT,
    no_contest_reason TEXT
);

CREATE INDEX fights_listing ON fights (kind, status, created_at, id);

CREATE TABLE corners (
    fight_id TEXT NOT NULL REFERENCES fights(id),
    corner TEXT NOT NULL CHECK (corner IN ('a', 'b')),
    data TEXT NOT NULL,
    PRIMARY KEY (fight_id, corner)
);

CREATE TABLE events (
    fight_id TEXT NOT NULL REFERENCES fights(id),
    id INTEGER NOT NULL CHECK (id >= 1),
    data TEXT NOT NULL,
    PRIMARY KEY (fight_id, id)
);

CREATE TRIGGER events_no_replace BEFORE INSERT ON events
WHEN EXISTS (SELECT 1 FROM events WHERE fight_id = NEW.fight_id AND id = NEW.id)
BEGIN
    SELECT RAISE(ABORT, 'Events are append only');
END;

CREATE TRIGGER events_no_update BEFORE UPDATE ON events
BEGIN
    SELECT RAISE(ABORT, 'Events are append only');
END;

CREATE TRIGGER events_no_delete BEFORE DELETE ON events
BEGIN
    SELECT RAISE(ABORT, 'Events are append only');
END;
