-- The SHA-256 of the exact patch that was inspected and graded. A ruling counts for that patch only.
CREATE TABLE fight_patches (
    fight_id TEXT NOT NULL REFERENCES fights(id),
    corner TEXT NOT NULL CHECK (corner IN ('a', 'b')),
    sha256 TEXT NOT NULL CHECK (length(sha256) = 64),
    PRIMARY KEY (fight_id, corner)
);

-- What the owner ruled, when, and about which patch.
CREATE TABLE rulings (
    fight_id TEXT NOT NULL REFERENCES fights(id),
    corner TEXT NOT NULL CHECK (corner IN ('a', 'b')),
    review INTEGER NOT NULL CHECK (review >= 0),
    code TEXT NOT NULL,
    ruling TEXT NOT NULL CHECK (ruling IN ('foul', 'allowed')),
    note TEXT,
    patch_sha256 TEXT NOT NULL,
    ruled_at TEXT NOT NULL,
    PRIMARY KEY (fight_id, corner, review),
    FOREIGN KEY (fight_id, corner) REFERENCES fight_patches(fight_id, corner)
);

CREATE TRIGGER rulings_only_for_the_patch BEFORE INSERT ON rulings
WHEN NOT EXISTS (SELECT 1 FROM fight_patches WHERE fight_id = NEW.fight_id AND corner = NEW.corner AND sha256 = NEW.patch_sha256)
BEGIN
    SELECT RAISE(ABORT, 'A ruling belongs to the exact patch of the fight');
END;

CREATE TRIGGER fight_patches_no_replace BEFORE INSERT ON fight_patches
WHEN EXISTS (SELECT 1 FROM fight_patches WHERE fight_id = NEW.fight_id AND corner = NEW.corner)
BEGIN
    SELECT RAISE(ABORT, 'The patch of a fight never changes');
END;

CREATE TRIGGER fight_patches_no_update BEFORE UPDATE ON fight_patches
BEGIN
    SELECT RAISE(ABORT, 'The patch of a fight never changes');
END;

CREATE TRIGGER fight_patches_no_delete BEFORE DELETE ON fight_patches
BEGIN
    SELECT RAISE(ABORT, 'The patch of a fight never changes');
END;

CREATE TRIGGER rulings_no_replace BEFORE INSERT ON rulings
WHEN EXISTS (SELECT 1 FROM rulings WHERE fight_id = NEW.fight_id AND corner = NEW.corner AND review = NEW.review)
BEGIN
    SELECT RAISE(ABORT, 'A ruling never changes');
END;

CREATE TRIGGER rulings_no_update BEFORE UPDATE ON rulings
BEGIN
    SELECT RAISE(ABORT, 'A ruling never changes');
END;

CREATE TRIGGER rulings_no_delete BEFORE DELETE ON rulings
BEGIN
    SELECT RAISE(ABORT, 'A ruling never changes');
END;
