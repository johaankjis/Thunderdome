CREATE TABLE export_approvals (
    fight_id TEXT PRIMARY KEY NOT NULL REFERENCES fights(id),
    manifest_sha256 TEXT NOT NULL,
    approved_at TEXT NOT NULL
) WITHOUT ROWID;

CREATE TRIGGER export_approvals_no_replace BEFORE INSERT ON export_approvals
WHEN EXISTS (SELECT 1 FROM export_approvals WHERE fight_id = NEW.fight_id)
BEGIN
    SELECT RAISE(ABORT, 'Export approvals are never changed');
END;

CREATE TRIGGER export_approvals_no_update BEFORE UPDATE ON export_approvals
BEGIN
    SELECT RAISE(ABORT, 'Export approvals are never changed');
END;

CREATE TRIGGER export_approvals_no_delete BEFORE DELETE ON export_approvals
BEGIN
    SELECT RAISE(ABORT, 'Export approvals are never changed');
END;
