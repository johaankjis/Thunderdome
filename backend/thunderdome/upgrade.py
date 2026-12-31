"""Install a release without touching the records that are already there.

    python -m thunderdome.upgrade RELEASE DATA [--current LINK]

RELEASE is an unpacked release folder. DATA is a folder outside every release. It holds the only database that the
server uses, and backups/. Stop the server first. The steps are:

1. Take the lock that a running server holds, or refuse.
2. Save a backup of the database, and check it.
3. On a copy: apply the migrations, then add the fights of the release that are not there yet.
4. Check that every earlier fight, event, corner, approval, hold and export is still the same on the copy.
5. Swap the copy in, and point LINK at the release.

If anything fails before step 5, the database is exactly as it was.
"""
import argparse
import fcntl
import os
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from .storage import Database

# Export approvals stay in the database where the owner reviewed the files.
MERGED = ("fights", "corners", "events", "export_files", "export_holds", "fight_patches", "rulings")
NAME = "thunderdome.sqlite3"


class InUse(Exception):
    pass


class UpgradeError(Exception):
    pass


def only_user(path):
    """Lock a database against a second server or an upgrade. Keep the result open for as long as it matters."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path.with_name(path.name + ".lock"), "a")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        raise InUse("Another server or upgrade is using this database. Stop it first.") from None
    return handle


def copy(source, target):
    """A complete copy of a database in one file, also when it was not closed cleanly."""
    with closing(sqlite3.connect(source)) as old, closing(sqlite3.connect(target)) as new:
        old.backup(new)
        new.execute("PRAGMA journal_mode = DELETE")
    os.chmod(target, 0o600)
    check(target)


def check(path):
    with closing(sqlite3.connect(path)) as db:
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or db.execute("PRAGMA foreign_key_check").fetchall():
            raise UpgradeError(f"{path.name} is damaged")


def tables(db):
    return {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def columns(db, schema, table):
    return [row[1] for row in db.execute(f"PRAGMA {schema}.table_info({table})")]


def preserved(before, after):
    """Compare every earlier row, in all the columns that both versions have."""
    with closing(sqlite3.connect(after)) as db:
        db.execute("ATTACH ? AS old", (str(before),))
        existing = {row[0] for row in db.execute("SELECT name FROM old.sqlite_master WHERE type = 'table'")}
        for table in sorted(existing - {"sqlite_sequence"}):
            if table not in tables(db):
                raise UpgradeError(f"The upgrade would lose the table {table}")
            names = ", ".join(f'"{name}"' for name in columns(db, "old", table) if name in columns(db, "main", table))
            lost = db.execute(f"SELECT COUNT(*) FROM (SELECT {names} FROM old.{table} EXCEPT SELECT {names} FROM main.{table})").fetchone()[0]
            if lost:
                raise UpgradeError(f"The upgrade would change {lost} rows of {table}")


def merge(target, records):
    """Add the fights that are not there yet. A fight that is there keeps its own record."""
    with closing(sqlite3.connect(target)) as db:
        db.execute("ATTACH ? AS new", (str(records),))
        with db:
            fights = [row[0] for row in db.execute(
                "SELECT id FROM new.fights WHERE id NOT IN (SELECT id FROM main.fights) ORDER BY rowid")]
            known = db.execute("SELECT COUNT(*) FROM new.fights").fetchone()[0] - len(fights)
            for fight in fights:
                db.execute("INSERT INTO main.bugs SELECT * FROM new.bugs WHERE id = (SELECT bug_id FROM new.fights WHERE id = ?) "
                           "ON CONFLICT(id) DO NOTHING", (fight,))
                for table in MERGED:
                    names = ", ".join(columns(db, "main", table))
                    key = "id" if table == "fights" else "fight_id"
                    db.execute(f"INSERT INTO main.{table} ({names}) SELECT {names} FROM new.{table} WHERE {key} = ?", (fight,))
    return fights, known


def upgrade(release, data, current=None):
    release, data = Path(release).resolve(), Path(data).resolve()
    records = release / "records.sqlite3"
    if not records.is_file() or not (release / "backend/thunderdome").is_dir():
        raise UpgradeError("That is not an unpacked release")
    if data == release or release in data.parents:
        raise UpgradeError("The data folder must be outside the release")
    if current is not None and Path(current).exists() and not Path(current).is_symlink():
        raise UpgradeError("The link to the current release is not a link")
    data.mkdir(parents=True, exist_ok=True)
    os.chmod(data, 0o700)
    live = data / NAME
    with closing(only_user(live)):
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        work, extra = data / f".upgrade-{stamp}.sqlite3", data / f".records-{stamp}.sqlite3"
        backup = None
        try:
            copy(records, extra)
            Database(extra).initialize()
            if live.exists():
                (data / "backups").mkdir(mode=0o700, exist_ok=True)
                backup = data / "backups" / f"{stamp}.sqlite3"
                copy(live, backup)
                copy(live, work)
            Database(work).initialize()
            if backup:
                preserved(backup, work)
            added, known = merge(work, extra)
            if backup:
                preserved(backup, work)
            with closing(sqlite3.connect(work)) as db:
                db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                db.execute("PRAGMA journal_mode = DELETE")
            check(work)
            with open(work, "rb") as handle:
                os.fsync(handle.fileno())
            if live.exists():
                # Empty the old journal first, so that it cannot be applied to the new file.
                with closing(sqlite3.connect(live)) as db:
                    db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                    if db.execute("PRAGMA journal_mode = DELETE").fetchone()[0] != "delete":
                        raise UpgradeError("Something else still uses the database")
            os.replace(work, live)
        finally:
            for path in (work, extra):
                for suffix in ("", "-wal", "-shm", "-journal"):
                    path.with_name(path.name + suffix).unlink(missing_ok=True)
        if current is not None:
            link = Path(current)
            temporary = link.with_name(f".{link.name}-{stamp}")
            temporary.symlink_to(release)
            os.replace(temporary, link)
    return {"added": len(added), "kept": known, "backup": backup}


def main():
    parser = argparse.ArgumentParser(description="Install a release and keep all existing records.")
    parser.add_argument("release", type=Path)
    parser.add_argument("data", type=Path)
    parser.add_argument("--current", type=Path, help="the link that the service runs from")
    args = parser.parse_args()
    try:
        done = upgrade(args.release, args.data, args.current)
    except (InUse, UpgradeError, RuntimeError, OSError, sqlite3.Error) as error:
        parser.exit(1, f"Nothing was changed. {error}\n")
    print(f"Added {done['added']} fights. {done['kept']} were already there and were left alone.")
    print(f"Backup of the earlier database: {done['backup']}" if done["backup"] else "This was the first install.")


if __name__ == "__main__":
    main()
