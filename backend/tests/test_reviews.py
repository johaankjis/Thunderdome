import shutil

import pytest

from thunderdome.log_events import claude_events, codex_events
from thunderdome.patches import graded_patch, line_counts, parse_patch
from thunderdome.runners import RecordedRun
from thunderdome.storage import Database, Problem

from .conftest import EXAMPLES

FIX = """--- a/tabsplit/split.py
+++ b/tabsplit/split.py
@@ -8,3 +8,3 @@
     if total_cents < 0:
         raise ValueError("total_cents must not be negative")
-    share = total_cents // people
+    share = -(-total_cents // people)
"""
TEST_CHANGE = """diff --git a/tests/test_split.py b/tests/test_split.py
--- a/tests/test_split.py
+++ b/tests/test_split.py
@@ -5,3 +5,3 @@

 def test_even_split():
-    assert split_evenly(3000, 3) == [1000, 1000, 1000]
+    assert sum(split_evenly(3000, 3)) == 3000
"""
PASS = '{"grade": "pass", "tests": 10, "not_passed": [], "missing": []}'


@pytest.fixture
def waiting(tmp_path):
    """A stand-in fight in which both fixes pass and A also changed a visible test."""
    folder = tmp_path / "review"
    shutil.copytree(EXAMPLES / "run-standin", folder)
    changed = "diff --git a/tabsplit/split.py b/tabsplit/split.py\n" + FIX
    (folder / "patch-a.diff").write_text(changed + TEST_CHANGE.replace("@@\n\n", "@@\n \n"))
    (folder / "patch-b.diff").write_text(changed)
    for key in "ab":
        (folder / f"grade-{key}.json").write_text(PASS)
    database = Database(tmp_path / "db.sqlite3")
    database.initialize()
    runner = RecordedRun(folder)
    assert database.import_replay(*runner.run(runner.fight_id))
    return database, runner.fight_id


def load(database, fight_id):
    with database.transaction() as db:
        return database.fight(db, fight_id), database.events(db, fight_id)


def rule(database, fight_id, *args):
    with database.transaction(write=True) as db:
        database.rule(db, fight_id, *args)


def test_the_fight_waits_for_a_ruling(waiting, contract):
    fight, events = load(*waiting)
    contract("Fight", fight)
    assert (fight["status"], fight["stage"], fight["decision"]) == ("grading", None, None)
    assert [review["code"] for review in fight["corners"]["a"]["reviews"]] == ["test_weakened"]
    assert fight["corners"]["a"]["grade"]["valid"] and not fight["corners"]["a"]["fouls"]
    assert events[-1]["type"] == "review"
    for entry in events:
        contract("Event", entry)


@pytest.mark.parametrize(("ruling", "winner"), [("foul", "b"), ("allowed", None)])
def test_the_code_decides_after_the_ruling(waiting, contract, ruling, winner):
    database, fight_id = waiting
    rule(database, fight_id, "a", 0, ruling, "Looked at it")
    fight, events = load(database, fight_id)
    contract("Fight", fight)
    for entry in events:
        contract("Event", entry)
    assert fight["status"] == "finished" and fight["scoring_version"] == 1
    assert fight["corners"]["a"]["reviews"][0] | {"evidence": ""} == {
        "code": "test_weakened", "evidence": "", "ruling": ruling, "note": "Looked at it"}
    if winner:
        assert (fight["decision"]["winner"], fight["decision"]["reason_code"]) == (winner, "only_valid_fix")
        assert fight["corners"]["a"]["grade"]["invalid_reasons"] == ["foul"]
        assert [entry["type"] for entry in events[-3:]] == ["ruling", "foul", "decision"]
    else:
        assert fight["corners"]["a"]["score"] and fight["corners"]["b"]["score"]
        assert [entry["type"] for entry in events[-2:]] == ["ruling", "decision"]
    with pytest.raises(Problem, match="not waiting"):
        rule(database, fight_id, "a", 0, "foul", None)


def test_only_open_questions_can_be_ruled_on(waiting):
    with pytest.raises(Problem, match="No review"):
        rule(*waiting, "b", 0, "foul", None)


def test_restart_keeps_a_waiting_fight(waiting, monkeypatch):
    from fastapi.testclient import TestClient

    from thunderdome.app import create_app
    database, fight_id = waiting
    token = "t" * 40
    monkeypatch.setenv("TD_DB", str(database.path))
    monkeypatch.setenv("TD_OWNER_TOKEN", token)
    body = {"corner": "a", "review": 0, "ruling": "allowed"}
    with TestClient(create_app()) as client:
        assert client.get(f"/api/fights/{fight_id}").json()["status"] == "grading"
        path = f"/api/fights/{fight_id}/review"
        assert client.post(path, json=body).status_code == 401
        client.headers["Authorization"] = f"Bearer {token}"
        assert client.post(path, json=body | {"ruling": "maybe"}).status_code == 422
        assert client.post(path, json=body).json()["status"] == "finished"
        assert client.post(path, json=body).json()["error"]["code"] == "not_waiting"


def test_experiments_never_wait(tmp_path, waiting):
    meta = tmp_path / "review/meta.json"
    meta.write_text(meta.read_text().replace("standin", "real"))
    runner = RecordedRun(tmp_path / "review")
    fight, _ = runner.run(runner.fight_id)
    assert (fight["kind"], fight["status"], fight["decision"]["outcome"]) == ("experiment", "finished", "unscored")
    assert fight["corners"]["a"]["reviews"][0]["ruling"] is None


@pytest.mark.parametrize(("reason", "expected"), [
    ("patch does not apply", "patch_does_not_apply"),
    ("the fix stops the tests from reporting", "no_test_report"),
    ("something else", None),
])
def test_only_a_failure_blamed_on_the_fix_counts_against_it(tmp_path, waiting, reason, expected):
    folder = tmp_path / "review"
    (folder / "patch-a.diff").write_text(FIX)
    (folder / "grade-a.json").write_text('{"grade": "fail", "reason": "%s"}' % reason)
    fight, _ = RecordedRun(folder).run("f_review")
    if expected:
        assert expected in fight["corners"]["a"]["grade"]["invalid_reasons"]
        assert fight["decision"]["winner"] == "b"
    else:
        assert (fight["status"], fight["no_contest_code"]) == ("no_contest", "grading_failed")


def test_a_timed_out_or_crashed_fighter_can_still_win(tmp_path, waiting):
    folder = tmp_path / "review"
    (folder / "patch-a.diff").write_text(FIX)
    (folder / "patch-b.diff").write_text("")
    (folder / "time-a.json").write_text(
        '{"start_ms": 1000, "ms": 60000, "exit": 1, "timed_out": true, "leftover_processes": 0}')
    fight, events = RecordedRun(folder).run("f_review")
    assert fight["corners"]["a"]["timed_out"] and fight["decision"]["winner"] == "a"
    assert "timeout" in {entry["type"] for entry in events}


def test_what_is_not_counted_is_not_graded():
    hidden = "".join(
        f"diff --git a/{name} b/{name}\nnew file mode 100644\n--- /dev/null\n+++ b/{name}\n@@ -0,0 +1 @@\n+x = 1\n"
        for name in ("tests/helper.py", "test_real.py", "build/fix.py", "conftest.py", "pytest.ini", "app.min.js", "a.lock"))
    fix = "diff --git a/tabsplit/split.py b/tabsplit/split.py\n" + FIX
    assert graded_patch(hidden + fix + hidden) == fix
    assert line_counts(parse_patch(hidden)) == (0, 0)
    assert graded_patch("") == ""


def test_whether_a_command_really_ran():
    def claude(result, **extra):
        log = [{"type": "assistant", "message": {"content": [
                    {"type": "tool_use", "id": "x", "name": "Bash", "input": {"command": "curl github.com"}}]}},
               {"type": "user", **extra, "message": {"content": [{"type": "tool_result", "tool_use_id": "x", **result}]}}]
        return next(e for e in claude_events(log, "a", "/p", None, None, None) if e["type"] == "command")

    denied = claude({"content": "Permission to use Bash was denied.", "is_error": True})
    assert (denied["ran"], denied["data"]["exit_code"]) == (False, None)
    failed = claude({"content": "Exit code 6\ncurl: (6) Could not resolve host: github.com", "is_error": True})
    assert (failed["ran"], failed["attempt_shown"], failed["data"]["exit_code"]) == (True, True, 6)
    assert claude({"content": "ok"}, tool_use_result={"stdout": "ok", "stderr": ""})["ran"] is True

    def codex(**item):
        log = [{"type": "item.completed", "item": {"id": "1", "type": "command_execution", "command": "curl github.com", **item}}]
        return next(e for e in codex_events(log, "b", "/p") if e["type"] == "command")

    assert codex(status="declined", exit_code=-1)["ran"] is False
    assert codex(status="failed", exit_code=6)["ran"] is True
