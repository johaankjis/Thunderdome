CREATE TABLE exports (
    fight_id TEXT PRIMARY KEY REFERENCES fights(id),
    status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'uploading', 'done', 'failed')),
    attempts INTEGER NOT NULL DEFAULT 0,
    next_attempt_at REAL,
    last_error TEXT,
    folder_id TEXT,
    files_done INTEGER NOT NULL DEFAULT 0,
    finished_at REAL,
    lease_token TEXT,
    lease_until REAL
);

CREATE INDEX exports_due ON exports (status, next_attempt_at, lease_until);
