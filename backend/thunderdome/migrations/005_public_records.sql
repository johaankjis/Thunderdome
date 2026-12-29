-- While any row here has not been lifted, nothing is exported.
CREATE TABLE export_holds (
    fight_id TEXT PRIMARY KEY REFERENCES fights(id),
    since TEXT NOT NULL,
    lifted_at TEXT
);

-- The exact files that were checked and approved for export. Nothing else is ever uploaded.
CREATE TABLE export_files (
    fight_id TEXT NOT NULL REFERENCES fights(id),
    position INTEGER NOT NULL,
    name TEXT NOT NULL CHECK (name IN (
        'bug.md', 'patch-a.diff', 'patch-b.diff', 'grades.json', 'events.jsonl', 'decision.json', 'manifest.json'
    )),
    sha256 TEXT NOT NULL,
    contents BLOB NOT NULL,
    PRIMARY KEY (fight_id, name),
    UNIQUE (fight_id, position)
);

CREATE TRIGGER export_files_no_replace BEFORE INSERT ON export_files
WHEN EXISTS (SELECT 1 FROM export_files WHERE fight_id = NEW.fight_id AND (name = NEW.name OR position = NEW.position))
BEGIN
    SELECT RAISE(ABORT, 'Approved files are never changed');
END;

CREATE TRIGGER export_files_no_update BEFORE UPDATE ON export_files
BEGIN
    SELECT RAISE(ABORT, 'Approved files are never changed');
END;

CREATE TRIGGER export_files_no_delete BEFORE DELETE ON export_files
BEGIN
    SELECT RAISE(ABORT, 'Approved files are never changed');
END;
