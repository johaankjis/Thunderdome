CREATE TABLE jobs (
    job_id TEXT PRIMARY KEY NOT NULL,
    fight_id TEXT NOT NULL REFERENCES fights(id),
    spec TEXT NOT NULL,
    spec_sha256 TEXT NOT NULL,
    approved_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('queued', 'claimed', 'reported', 'closed', 'expired')),
    claim_sha256 TEXT UNIQUE,
    claimed_at REAL,
    last_seen_at REAL,
    report TEXT
);
CREATE UNIQUE INDEX one_open_job ON jobs ((1)) WHERE state IN ('queued', 'claimed', 'reported');

CREATE TRIGGER job_identity_fixed
BEFORE UPDATE OF job_id, fight_id, spec, spec_sha256, approved_at, expires_at ON jobs
BEGIN
    SELECT RAISE(ABORT, 'Job identity cannot change');
END;

CREATE TRIGGER jobs_cannot_be_deleted
BEFORE DELETE ON jobs
BEGIN
    SELECT RAISE(ABORT, 'Jobs cannot be deleted');
END;

CREATE TRIGGER job_report_fixed
BEFORE UPDATE OF report ON jobs
WHEN OLD.report IS NOT NULL AND NEW.report IS NOT OLD.report
BEGIN
    SELECT RAISE(ABORT, 'Job report cannot change');
END;

CREATE TABLE worker_presence (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    last_seen_at REAL NOT NULL
);

-- REPLACE must not remove a job through a unique constraint.
CREATE TRIGGER jobs_no_replace
BEFORE INSERT ON jobs
WHEN EXISTS (
    SELECT 1 FROM jobs
    WHERE job_id = NEW.job_id OR claim_sha256 = NEW.claim_sha256
      OR (state IN ('queued', 'claimed', 'reported') AND NEW.state IN ('queued', 'claimed', 'reported'))
)
BEGIN
    SELECT RAISE(ABORT, 'Jobs cannot be replaced');
END;

CREATE TRIGGER jobs_no_replace_on_update
BEFORE UPDATE OF claim_sha256, state ON jobs
WHEN EXISTS (
    SELECT 1 FROM jobs
    WHERE job_id <> NEW.job_id
      AND (claim_sha256 = NEW.claim_sha256
        OR (state IN ('queued', 'claimed', 'reported') AND NEW.state IN ('queued', 'claimed', 'reported')))
)
BEGIN
    SELECT RAISE(ABORT, 'Jobs cannot be replaced');
END;
