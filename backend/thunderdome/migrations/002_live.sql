ALTER TABLE fights ADD COLUMN stage TEXT CHECK (stage IN ('preparing', 'fighting', 'grading', 'stopping'));
ALTER TABLE fights ADD COLUMN no_contest_code TEXT CHECK (no_contest_code IN (
    'login', 'usage_limit', 'setup_failed', 'provider_failure', 'grading_failed', 'cleanup_failed',
    'cancelled', 'timed_out', 'referee_restarted', 'unsafe_output', 'other'
));
ALTER TABLE fights ADD COLUMN standin TEXT;
ALTER TABLE fights ADD COLUMN requested_tools TEXT;
ALTER TABLE fights ADD COLUMN referee_pid INTEGER;
ALTER TABLE fights ADD COLUMN referee_start TEXT;
ALTER TABLE fights ADD COLUMN controller_pid INTEGER;
ALTER TABLE fights ADD COLUMN controller_start TEXT;
ALTER TABLE fights ADD COLUMN stop_code TEXT;
ALTER TABLE fights ADD COLUMN stopped_at REAL;
UPDATE fights SET no_contest_code = 'other' WHERE status = 'no_contest';
CREATE UNIQUE INDEX one_active_fight ON fights ((1)) WHERE stage IS NOT NULL;
