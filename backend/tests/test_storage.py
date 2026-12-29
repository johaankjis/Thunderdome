import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

from thunderdome.live import LiveController
from thunderdome.records import scoreboard
from thunderdome.storage import Database, Problem, event

STATUSES = ("pending", "running", "grading", "finished", "no_contest")
ALLOWED = {
    ("pending", "running"), ("running", "grading"), ("grading", "finished"),
    ("pending", "no_contest"), ("running", "no_contest"), ("grading", "no_contest"),
}


def pending(database):
    bug = database.create_bug({"type": "python", "title": "Correct the count", "report": "The count is wrong."})
    fighter = {"tool": "claude", "tool_name": "Claude Code"}
    return database.create_fight({
        "bug_id": bug["id"], "kind": "official", "limit_ms": 1000, "a": fighter, "b": fighter,
    })["id"]


def reach(database, db, fight_id, status):
    if status == "no_contest":
        database.transition(db, fight_id, "no_contest", reason="Setup failed")
    else:
        for target in STATUSES[1:STATUSES.index(status) + 1]:
            database.transition(db, fight_id, target)


@pytest.mark.parametrize("current", STATUSES)
@pytest.mark.parametrize("target", STATUSES)
def test_transitions(tmp_path, current, target):
    database = Database(tmp_path / "fights.sqlite")
    database.initialize()
    fight_id = pending(database)
    with database.transaction(write=True) as db:
        reach(database, db, fight_id, current)
    if (current, target) in ALLOWED:
        with database.transaction(write=True) as db:
            database.transition(db, fight_id, target, reason="Setup failed")
    else:
        with pytest.raises(Problem) as exc, database.transaction(write=True) as db:
            database.transition(db, fight_id, target)
        assert exc.value.status == 409
        assert exc.value.code == ("already_over" if current in {"finished", "no_contest"} else "invalid_transition")
    with database.transaction() as db:
        assert database.fight(db, fight_id)["status"] == (target if (current, target) in ALLOWED else current)


def test_restart_recovery_and_append_only(tmp_path):
    database = Database(tmp_path / "fights.sqlite")
    database.initialize()
    ids = {status: pending(database) for status in ("pending", "running", "grading")}
    with database.transaction(write=True) as db:
        for status, fight_id in ids.items():
            reach(database, db, fight_id, status)
    for _ in range(2):
        referee = LiveController(database, "off")
        referee.initialize()
        referee.shutdown()
    with database.transaction(write=True) as db:
        assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert db.execute("PRAGMA user_version").fetchone()[0] >= 2
        assert database.fight(db, ids["pending"])["status"] == "pending"
        for fight_id in (ids["running"], ids["grading"]):
            fight = database.fight(db, fight_id)
            assert fight["status"] == "no_contest"
            assert fight["no_contest_reason"] == "The referee restarted during the fight"
            assert fight["no_contest_code"] == "referee_restarted"
            assert [e["type"] for e in database.events(db, fight_id)] == ["fight_start", "no_contest"]
        for statement in (
            "DELETE FROM events", "UPDATE events SET data = '{}'",
            "INSERT OR REPLACE INTO events SELECT fight_id, id, '{}' FROM events LIMIT 1",
        ):
            with pytest.raises(sqlite3.IntegrityError, match="append only"):
                db.execute(statement)


def test_competing_no_contest_requests_are_atomic(tmp_path):
    database = Database(tmp_path / "fights.sqlite")
    database.initialize()
    fight_id = pending(database)

    def cancel(reason):
        try:
            with database.transaction(write=True) as db:
                database.transition(db, fight_id, "no_contest", reason=reason)
                return True
        except Problem as exc:
            assert exc.code == "already_over"
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(cancel, ["Reason 1", "Reason 2"])) == [False, True]
    with database.transaction() as db:
        [item] = database.events(db, fight_id)
        assert item["data"]["reason"] == database.fight(db, fight_id)["no_contest_reason"]


def fight(outcome, winner=None, *, kind="official", status="finished", a_time=None, b_time=None, version="1"):
    return {
        "kind": kind, "status": status, "bug": {"type": "python"},
        "decision": {"outcome": outcome, "winner": winner},
        "corners": {
            key: {"tool": key, "tool_name": key.upper(), "time_ms": time, "version": version,
                  "model": "test", "grade": {"valid": time is not None}}
            for key, time in (("a", a_time), ("b", b_time))
        },
    }


def test_scoreboard_denominators_medians_and_kind(contract):
    fights = [
        fight("win", "a", a_time=101, b_time=704),
        fight("draw", a_time=200, b_time=202),
        fight("no_winner", version="2"),
        fight(None, status="no_contest", b_time=10),
        fight("win", "b", kind="sample", b_time=5),
        fight("unscored", kind="experiment", a_time=1),
        fight(None, status="grading"),
    ]
    board = contract("Scoreboard", scoreboard("official", fights))
    assert (board["total_fights"], board["no_contests"]) == (3, 1)
    a, b = board["tools"]
    assert a["overall"] == {
        "fights": 3, "wins": 1, "draws": 1, "losses": 1, "valid_fixes": 2, "enough": True,
        "win_rate": 1 / 3, "valid_fix_rate": 2 / 3, "median_valid_time_ms": 150.5,
    }
    assert b["overall"]["losses"] == 2
    assert a["by_type"]["python"] == a["overall"]
    assert a["versions"][0]["record"]["fights"] == 2
    assert a["versions"][0]["record"]["win_rate"] is None
    assert not a["versions"][0]["record"]["enough"]
    assert a["versions"][1]["version"] == "2"
    sample = contract("Scoreboard", scoreboard("sample", fights))
    assert sample["total_fights"] == 1
    assert sample["no_contests"] == 0
    assert sample["tools"][1]["overall"]["valid_fix_rate"] is None


def test_records_of_an_older_version_are_kept_but_never_shown_raw(tmp_path, contract):
    database = Database(tmp_path / "fights.sqlite")
    database.initialize()
    fight_id = pending(database)
    raw = [("command", {"command": "git commit -m my-made-up-word", "exit_code": 0}), ("message", {"message": "my-made-up-word"}),
           ("file_edit", {"paths": ["my-made-up-word.py", "tabsplit/split.py"]})]
    with database.transaction(write=True) as db:
        for number, (kind, data) in enumerate(raw, 1):
            db.execute("INSERT INTO events VALUES (?, ?, ?)", (fight_id, number, json.dumps(
                {"type": kind, "data": data, "text": "my-made-up-word", "corner": "a", "t_ms": None, "fight_id": fight_id, "id": number})))
        db.execute("UPDATE corners SET data = json_remove(json_set(data, '$.patch', '+x = [redacted]'), '$.patch_status', '$.reviews')")
        events = [contract("Event", entry) for entry in database.events(db, fight_id)]
        fight = contract("Fight", database.fight(db, fight_id))
        assert "my-made-up-word" in db.execute("SELECT group_concat(data) FROM events").fetchone()[0]
    assert "my-made-up-word" not in json.dumps(events)
    assert events[2]["data"] == {"paths": ["tabsplit/split.py"], "other_files": 1}
    assert {(corner["patch"], corner["patch_status"]) for corner in fight["corners"].values()} == {(None, "withheld")}


def test_a_raw_event_cannot_be_saved(tmp_path):
    database = Database(tmp_path / "fights.sqlite")
    database.initialize()
    fight_id = pending(database)
    good = event("command", {"command": "ls", "exit_code": 0}, "a")
    for change in ({"text": "ls my-made-up-word"}, {"data": {"command": "ls my-made-up-word", "exit_code": 0}}):
        with pytest.raises(ValueError), database.transaction(write=True) as db:
            database.append_events(db, fight_id, [{**good, **change}])
