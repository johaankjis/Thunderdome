import json
import os
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing

import pytest

from thunderdome import upgrade as module
from thunderdome.exports import ExportWorker
from thunderdome.runners import RecordedRun, import_recording
from thunderdome.seed_samples import seed
from thunderdome.storage import MIGRATIONS, Database, event
from thunderdome.upgrade import InUse, UpgradeError, only_user, upgrade

from .conftest import EXAMPLES, ROOT


def recorded(tmp_path, database, name):
    folder = tmp_path / "recordings" / name
    shutil.copytree(EXAMPLES / "run-standin", folder)
    meta = json.loads((folder / "meta.json").read_text())
    (folder / "meta.json").write_text(json.dumps({**meta, "mode": "real"}))
    runner = RecordedRun(folder)
    assert import_recording(database, runner, runner.fight_id)
    return runner.fight_id


def release(tmp_path, name, *recordings):
    folder = tmp_path / "releases" / name
    (folder / "backend/thunderdome").mkdir(parents=True)
    database = Database(folder / "records.sqlite3")
    database.initialize()
    seed(database)
    for item in recordings:
        recorded(tmp_path / name, database, item)
    return folder


def contents(path):
    with closing(sqlite3.connect(path)) as db:
        names = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]
        return {name: set(db.execute(f"SELECT * FROM {name}")) for name in names}


@pytest.fixture
def installed(tmp_path):
    """A server that has been used: its own fights, a finished export, a failed one and a lifted hold."""
    first = release(tmp_path, "one", "shared")
    data, link = tmp_path / "data", tmp_path / "current"
    done = upgrade(first, data, link)
    assert (done["added"], done["kept"], done["backup"]) == (4, 0, None)
    database = Database(data / "thunderdome.sqlite3")
    recorded(tmp_path, database, "own")
    with database.transaction(write=True) as db:
        db.execute("INSERT INTO exports (fight_id, status, attempts, folder_id, files_done, finished_at) VALUES ('f_shared', 'done', 1, '77', 7, 5.0)")
        db.execute("INSERT INTO exports (fight_id, status, attempts, last_error) VALUES ('f_own', 'failed', 10, 'Box returned HTTP 500')")
        database.hold_exports(db, "f_own")
        db.execute("UPDATE export_holds SET lifted_at = 'x'")
    return tmp_path, database, link


def test_an_upgrade_keeps_every_record_and_adds_new_fights(installed):
    tmp_path, database, link = installed
    before = contents(database.path)
    second = release(tmp_path, "two", "shared", "new")
    with closing(sqlite3.connect(second / "records.sqlite3")) as db, db:
        db.execute("UPDATE fights SET created_at = 'changed' WHERE id = 'f_shared'")  # The record that is there wins.
    done = upgrade(second, database.path.parent, link)
    assert (done["added"], done["kept"]) == (1, 4)
    after = contents(database.path)
    for table, rows in before.items():
        assert rows <= after[table], table
    assert after["exports"] == before["exports"] and after["export_holds"] == before["export_holds"]
    assert {row[0] for row in after["fights"]} - {row[0] for row in before["fights"]} == {"f_new"}
    assert {row[0] for row in after["export_files"]} == {"f_shared", "f_own", "f_new"}
    assert contents(done["backup"]) == before
    assert link.resolve() == second
    assert oct(done["backup"].stat().st_mode & 0o777) == "0o600"
    assert not [path.name for path in database.path.parent.iterdir() if path.name.startswith(".")]
    again = upgrade(second, database.path.parent, link)
    assert (again["added"], contents(database.path)) == (0, after)
    with database.transaction(write=True) as db, pytest.raises(sqlite3.IntegrityError, match="append only"):
        db.execute("DELETE FROM events")


def test_export_approval_stays_on_the_machine_where_it_was_given(installed):
    tmp_path, database, _ = installed
    release_folder = release(tmp_path, "two", "new")
    for source, fight_id in ((database, "f_own"), (Database(release_folder / "records.sqlite3"), "f_new")):
        worker = ExportWorker(source)
        manifest = worker.review_files(fight_id)["manifest_sha256"]
        assert worker.approve(fight_id, manifest)["approved"]
    approvals = contents(database.path)["export_approvals"]
    upgrade(release_folder, database.path.parent)
    assert contents(database.path)["export_approvals"] == approvals
    assert ExportWorker(database).review_files("f_new")["approved"] is False


def test_an_imported_leak_holds_exports_and_an_upgrade_carries_the_hold_along(installed):
    tmp_path, database, link = installed
    second = release(tmp_path, "two")
    folder = tmp_path / "leaky"
    shutil.copytree(EXAMPLES / "run-standin", folder)
    (folder / "stderr-a.txt").write_text("sk-" + "ant-" + "x" * 24)
    records = Database(second / "records.sqlite3")
    assert import_recording(records, RecordedRun(folder), "f_leaky")
    with closing(sqlite3.connect(records.path)) as db:
        assert db.execute("SELECT no_contest_code FROM fights WHERE id = 'f_leaky'").fetchone() == ("unsafe_output",)
        assert db.execute("SELECT fight_id, lifted_at FROM export_holds").fetchall() == [("f_leaky", None)]
    upgrade(second, database.path.parent, link)
    assert ("f_leaky", None) in {(row[0], row[2]) for row in contents(database.path)["export_holds"]}


@pytest.mark.parametrize("name", ["events-a.jsonl", "stderr-b.txt", "models-b.json"])
def test_a_recording_with_a_file_over_the_real_limit_is_kept_unsafe_and_on_hold(tmp_path, name):
    from thunderdome.publication import MAX_LOG
    assert MAX_LOG == 32 * 1024 * 1024  # The real limit, on purpose. A smaller one hid a mistake once.
    folder = tmp_path / "runs" / "20261230T010203Z"
    shutil.copytree(EXAMPLES / "run-standin", folder)
    line = b'{"type":"assistant","message":{"content":[{"type":"text","text":"PRIVATE-WORDS ' + b"x" * 1000 + b'"}]}}\n'
    with open(folder / name, "wb") as file:
        file.writelines([line] * (MAX_LOG // len(line) + 1))
    assert (folder / name).stat().st_size > MAX_LOG
    path = tmp_path / "records.sqlite3"
    done = subprocess.run([sys.executable, "-m", "thunderdome.import_run", folder], cwd=ROOT / "backend", capture_output=True,
                          text=True, env={"PATH": "/usr/bin:/bin", "TD_DB": str(path), "PYTHONDONTWRITEBYTECODE": "1"})
    assert (done.returncode, done.stderr) == (0, "")
    with closing(sqlite3.connect(path)) as db:
        fight = ("f_20261230T010203Z",)
        assert db.execute("SELECT id, status, no_contest_code FROM fights").fetchall() == [(*fight, "no_contest", "unsafe_output")]
        assert db.execute("SELECT fight_id, lifted_at FROM export_holds").fetchall() == [(*fight, None)]
        assert db.execute("SELECT COUNT(*) FROM export_files").fetchone() == (0,)
        assert {json.loads(row[0])["type"] for row in db.execute("SELECT data FROM events")} <= {"fight_start", "finished", "crash", "timeout", "no_contest"}
        assert not any("PRIVATE-WORDS" in line for line in db.iterdump())


def test_a_list_of_models_that_is_far_too_long_names_no_model(tmp_path):
    folder = tmp_path / "models"
    shutil.copytree(EXAMPLES / "run-standin", folder)
    (folder / "models-b.json").write_text("[" + '"made-up",' * 1_000_000 + '"x"]')
    assert RecordedRun(folder).run("f_models")[0]["status"] == "finished"


def test_unwritten_journal_entries_are_kept(installed):
    tmp_path, database, link = installed
    # As a server leaves it that was killed: the last changes are only in the journal.
    subprocess.run([sys.executable, "-c", "import os, sqlite3, sys; db = sqlite3.connect(sys.argv[1]); "
                    "db.execute('PRAGMA journal_mode = WAL'); db.execute(\"UPDATE exports SET attempts = 9 WHERE fight_id = 'f_own'\"); "
                    "db.commit(); os._exit(0)", database.path], check=True)
    assert database.path.with_name(database.path.name + "-wal").stat().st_size
    done = upgrade(release(tmp_path, "two"), database.path.parent, link)
    for path in (done["backup"], database.path):
        with closing(sqlite3.connect(path)) as db:
            assert db.execute("SELECT attempts FROM exports WHERE fight_id = 'f_own'").fetchone() == (9,)


def test_a_database_of_the_first_version_is_migrated(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    old = {"type": "command", "data": {"command": "echo raw", "exit_code": 0}, "text": "Ran echo raw", "corner": "a", "t_ms": 1,
           "fight_id": "f_old", "id": 1}
    with closing(sqlite3.connect(data / "thunderdome.sqlite3")) as db:
        for number in (1, 2, 3, 4):
            db.executescript(MIGRATIONS[number].read_text())
        db.execute("PRAGMA user_version = 4")
        db.execute("INSERT INTO bugs VALUES ('b_old', 'Old', 'python', 'x')")
        db.execute("INSERT INTO fights (id, bug_id, kind, status, limit_ms, created_at) VALUES ('f_old', 'b_old', 'experiment', 'finished', 1000, '2026')")
        db.execute("INSERT INTO events VALUES ('f_old', 1, ?)", (json.dumps(old),))
        db.execute("INSERT INTO exports (fight_id, status) VALUES ('f_old', 'done')")
        db.commit()
    before = contents(data / "thunderdome.sqlite3")
    upgrade(release(tmp_path, "one"), data)
    after = contents(data / "thunderdome.sqlite3")
    assert all(rows <= after[table] for table, rows in before.items())
    database = Database(data / "thunderdome.sqlite3")
    with database.transaction() as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == max(MIGRATIONS)
        assert database.events(db, "f_old")[0]["data"] == {"programs": ["echo"], "exit_code": 0}


@pytest.mark.parametrize("failure", ["merge", "preserved", "check", "initialize"])
def test_a_failed_upgrade_changes_nothing(installed, monkeypatch, failure):
    tmp_path, database, link = installed
    before, target = contents(database.path), link.resolve()
    second = release(tmp_path, "two", "new")

    def fail(*_args):
        raise UpgradeError("On purpose")
    if failure == "initialize":
        monkeypatch.setattr(Database, failure, fail)
    else:
        monkeypatch.setattr(module, failure, fail)
    with pytest.raises(UpgradeError):
        upgrade(second, database.path.parent, link)
    assert contents(database.path) == before and link.resolve() == target
    assert not [path.name for path in database.path.parent.iterdir() if path.name.startswith(".")]


def test_a_migration_that_loses_records_is_refused(installed, monkeypatch):
    tmp_path, database, link = installed
    before = contents(database.path)
    initialize = Database.initialize

    def lossy(self):
        initialize(self)
        if self.path.name.startswith(".upgrade"):
            with self.transaction(write=True) as db:
                db.execute("DELETE FROM exports WHERE status = 'done'")
    monkeypatch.setattr(Database, "initialize", lossy)
    with pytest.raises(UpgradeError, match="1 rows of exports"):
        upgrade(release(tmp_path, "two"), database.path.parent, link)
    assert contents(database.path) == before


def test_a_running_server_blocks_an_upgrade_and_a_second_server(installed):
    tmp_path, database, link = installed
    second = release(tmp_path, "two")
    with closing(only_user(database.path)):
        with pytest.raises(InUse):
            upgrade(second, database.path.parent, link)
        done = subprocess.run([sys.executable, "-m", "thunderdome", "--port", "1"], cwd=ROOT / "backend", capture_output=True, text=True,
                              env={**os.environ, "TD_DB": str(database.path)}, timeout=20)
        assert done.returncode == 1 and "Stop it first" in done.stderr
    assert link.resolve().name == "one"


def test_a_newer_database_and_wrong_folders_are_refused(installed):
    tmp_path, database, link = installed
    second = release(tmp_path, "two")
    with pytest.raises(UpgradeError, match="outside the release"):
        upgrade(second, second / "data")
    with pytest.raises(UpgradeError, match="not an unpacked release"):
        upgrade(tmp_path, database.path.parent)
    (tmp_path / "folder").mkdir()
    with pytest.raises(UpgradeError, match="not a link"):
        upgrade(second, database.path.parent, tmp_path / "folder")
    with closing(sqlite3.connect(database.path)) as db:
        db.execute("PRAGMA user_version = 99")
    with pytest.raises(RuntimeError, match="newer version"):
        upgrade(second, database.path.parent, link)
    with pytest.raises(RuntimeError, match="newer version"):
        database.initialize()


def test_a_damaged_database_is_refused(installed):
    tmp_path, database, link = installed
    with closing(sqlite3.connect(database.path)) as db:
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        db.execute("PRAGMA journal_mode = DELETE")
    damaged = bytearray(database.path.read_bytes())
    damaged[8192:12288] = b"\xff" * 4096
    database.path.write_bytes(damaged)
    with pytest.raises((UpgradeError, sqlite3.Error)):
        upgrade(release(tmp_path, "two"), database.path.parent, link)
    assert database.path.read_bytes() == damaged


def test_the_command_and_a_step_back(installed):
    """Going back means the old link and the backup that the upgrade named."""
    tmp_path, database, link = installed
    before, second = contents(database.path), release(tmp_path, "two", "new")
    done = subprocess.run([sys.executable, "-m", "thunderdome.upgrade", second, database.path.parent, "--current", link],
                          cwd=ROOT / "backend", capture_output=True, text=True)
    assert done.returncode == 0 and "Added 1 fights. 3 were already there" in done.stdout, done.stderr
    [backup] = (database.path.parent / "backups").iterdir()
    assert str(backup) in done.stdout
    shutil.copyfile(backup, database.path)
    assert contents(database.path) == before
    with database.transaction(write=True) as db:
        database.append_events(db, "f_own", [event("message", {}, "a")])


def reviewed(tmp_path, database, name, *, rule):
    """A stand-in fight in which A also changed a test, with or without the owner's ruling."""
    from hashlib import sha256

    from .test_reviews import FIX, PASS, TEST_CHANGE, Folder
    folder = tmp_path / "recordings" / name
    shutil.copytree(EXAMPLES / "run-standin", folder)
    fix = "diff --git a/tabsplit/split.py b/tabsplit/split.py\n" + FIX
    (folder / "patch-a.diff").write_text(fix + TEST_CHANGE.replace("@@\n\n", "@@\n \n"))
    (folder / "patch-b.diff").write_text(fix)
    for key in "ab":
        (folder / f"grade-{key}.json").write_text(PASS)
    runner = RecordedRun(folder)
    assert import_recording(database, runner, runner.fight_id)
    if rule:
        with database.transaction(write=True) as db:
            database.rule(db, runner.fight_id, "a", 0, "allowed", "Fine", sha256((folder / "patch-a.diff").read_bytes()).hexdigest(),
                          Folder(folder))
    return runner.fight_id, Folder(folder)


def test_an_upgrade_keeps_rulings_and_fights_that_wait_for_one(installed):
    tmp_path, database, link = installed
    ruled, _ = reviewed(tmp_path, database, "ruled", rule=True)
    waiting, folder = reviewed(tmp_path, database, "waiting", rule=False)
    before = contents(database.path)
    assert len(before["rulings"]) == 1 and len(before["fight_patches"]) >= 4
    second = release(tmp_path, "two")
    reviewed(tmp_path / "two", Database(second / "records.sqlite3"), "added", rule=True)
    assert upgrade(second, database.path.parent, link)["added"] == 1
    after = contents(database.path)
    for table, rows in before.items():
        assert rows <= after[table], table
    assert len(after["rulings"]) == 2
    with database.transaction(write=True) as db:
        assert database.fight(db, waiting)["status"] == "grading"
        database.rule(db, waiting, "a", 0, "foul", None, folder.digest("a"), folder)
        assert database.fight(db, waiting)["status"] == "finished"
        assert database.fight(db, ruled)["corners"]["a"]["reviews"][0]["ruling"] == "allowed"


def test_a_fight_that_waited_before_rulings_were_bound_can_only_be_a_no_contest(tmp_path, monkeypatch):
    from thunderdome.storage import Problem
    database = Database(tmp_path / "data/thunderdome.sqlite3")
    with monkeypatch.context() as patched:
        patched.setattr("thunderdome.storage.MIGRATIONS", {number: file for number, file in MIGRATIONS.items() if number < 6})
        patched.setattr(Database, "save_patches", staticmethod(lambda *_: None))
        database.initialize()
        waiting, folder = reviewed(tmp_path, database, "waiting", rule=False)
    before = contents(database.path)
    upgrade(release(tmp_path, "one"), database.path.parent)
    after = contents(database.path)
    assert all(rows <= after[table] for table, rows in before.items())
    with database.transaction(write=True) as db:
        with pytest.raises(Problem, match="no contest"):
            database.rule(db, waiting, "a", 0, "allowed", None, folder.digest("a"), folder)
        database.transition(db, waiting, "no_contest", reason="Its patch was never recorded.")
