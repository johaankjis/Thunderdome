-- A column's CHECK cannot be changed in place, so make the column again.
ALTER TABLE fights RENAME COLUMN no_contest_code TO old_no_contest_code;
ALTER TABLE fights ADD COLUMN no_contest_code TEXT CHECK (no_contest_code IN (
    'login', 'usage_limit', 'setup_failed', 'provider_failure', 'connection_lost', 'grading_failed',
    'cleanup_failed', 'cancelled', 'timed_out', 'referee_restarted', 'unsafe_output', 'other'
));
UPDATE fights SET no_contest_code = old_no_contest_code;
ALTER TABLE fights DROP COLUMN old_no_contest_code;
