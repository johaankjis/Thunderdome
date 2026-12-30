import shutil
import sqlite3
from hashlib import sha256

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
    database.folder = folder
    runner = RecordedRun(folder)
    assert database.import_replay(*runner.run(runner.fight_id))
    return database, runner.fight_id


def load(database, fight_id):
    with database.transaction() as db:
        return database.fight(db, fight_id), database.events(db, fight_id)


class Folder:
    """The original patches, as the live controller finds them."""

    def __init__(self, folder):
        self.folder = folder

    def original_patch(self, _fight_id, corner):
        path = self.folder / f"patch-{corner}.diff"
        return path.read_bytes() if path.exists() else None

    def digest(self, corner):
        return sha256(self.original_patch(None, corner)).hexdigest()


def rule(database, fight_id, corner, *args, digest=None):
    patches = Folder(database.folder)
    with database.transaction(write=True) as db:
        database.rule(db, fight_id, corner, *args, digest or patches.digest(corner), patches)


def test_the_fight_waits_for_a_ruling(waiting, contract):
    fight, events = load(*waiting)
    contract("Fight", fight)
    assert (fight["status"], fight["stage"], fight["decision"]) == ("grading", None, None)
    assert [review["code"] for review in fight["corners"]["a"]["reviews"]] == ["ungraded_change"]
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
        "code": "ungraded_change", "evidence": "", "ruling": ruling, "note": "Looked at it"}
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


TOKEN = "t" * 40


@pytest.fixture
def client(waiting, tmp_path, monkeypatch):
    """The server on that database, with the run folder where it looks for patches."""
    from fastapi.testclient import TestClient

    from thunderdome.app import create_app
    database, fight_id = waiting
    monkeypatch.setenv("TD_DB", str(database.path))
    monkeypatch.setenv("TD_OWNER_TOKEN", TOKEN)
    with TestClient(create_app(live_directory=tmp_path)) as client:
        client.path = f"/api/fights/{fight_id}"
        client.private = f"/api/owner/fights/{fight_id}/review"
        yield client


OWNER = {"Authorization": f"Bearer {TOKEN}"}


def test_restart_keeps_a_waiting_fight_and_only_the_owner_can_rule(client, contract):
    assert client.get(client.path).json()["status"] == "grading"
    path = client.path + "/review"
    for headers in ({}, {"Authorization": "Bearer " + "x" * 40}, {"Authorization": f"Basic {TOKEN}"}):
        assert client.post(path, json={}, headers=headers).status_code == 401
        assert client.get(client.private, headers=headers).status_code == 401
    shown = client.get(client.private, headers=OWNER)
    assert shown.headers["cache-control"] == "no-store"
    private = contract("PrivateReview", shown.json())
    assert private["corners"]["b"] is None and private["rulings"] == []
    corner = private["corners"]["a"]
    assert [(file["name"], file["change"]) for file in corner["files"]] == [("tests/test_split.py", "changed")]
    assert "-    assert split_evenly(3000, 3) == [1000, 1000, 1000]" in corner["files"][0]["diff"]
    assert corner["complete"] and corner["problem"] is None
    # Nothing of it is public, not even the digest.
    assert corner["patch_sha256"] not in client.get(client.path).text + client.get(client.path + "/events").text

    body = {"corner": "a", "review": 0, "ruling": "allowed", "patch_sha256": corner["patch_sha256"]}
    contract("ReviewInput", body)
    for change in ({"ruling": "maybe"}, {"patch_sha256": None}, {"patch_sha256": "x"}, {"score": 100}):
        assert client.post(path, json=body | change, headers=OWNER).status_code == 422
    assert client.post(path, json={key: body[key] for key in ("corner", "review", "ruling")}, headers=OWNER).status_code == 422
    wrong = client.post(path, json=body | {"patch_sha256": "0" * 64}, headers=OWNER)
    assert (wrong.status_code, wrong.json()["error"]["code"]) == (409, "patch_changed")
    assert client.get(client.path).json()["status"] == "grading"

    assert contract("Fight", client.post(path, json=body, headers=OWNER).json())["status"] == "finished"
    assert client.post(path, json=body, headers=OWNER).json()["error"]["code"] == "not_waiting"
    saved = contract("PrivateReview", client.get(client.private, headers=OWNER).json())["rulings"]
    assert [(item["corner"], item["review"], item["ruling"], item["patch_sha256"]) for item in saved] == [
        ("a", 0, "allowed", corner["patch_sha256"])]


def test_a_waiting_fight_has_no_score_and_no_record(client):
    def scoreboard():
        return client.get("/api/scoreboard?kind=sample").json()
    fight = client.get(client.path).json()
    assert fight["decision"] is None and fight["scoring_version"] is None and fight["ended_at"] is None
    assert [corner["score"] for corner in fight["corners"].values()] == [None, None]
    assert (scoreboard()["total_fights"], scoreboard()["tools"]) == (0, [])
    assert client.get(client.path + "/replay").json()["error"]["code"] == "not_finished"
    digest = client.get(client.private, headers=OWNER).json()["corners"]["a"]["patch_sha256"]
    client.post(client.path + "/review", headers=OWNER,
                json={"corner": "a", "review": 0, "ruling": "allowed", "patch_sha256": digest})
    assert scoreboard()["total_fights"] == 1


@pytest.mark.parametrize("change", ["other", "gone", "link"])
def test_no_ruling_counts_for_a_patch_that_changed(client, waiting, change):
    patch = waiting[0].folder / "patch-a.diff"
    digest = client.get(client.private, headers=OWNER).json()["corners"]["a"]["patch_sha256"]
    original = patch.read_bytes()
    if change == "other":
        patch.write_bytes(original + b"\n")
    else:
        patch.unlink()
        if change == "link":
            (waiting[0].folder / "elsewhere").write_bytes(original)
            patch.symlink_to(waiting[0].folder / "elsewhere")
    code = "patch_changed" if change == "other" else "patch_unavailable"
    shown = client.get(client.private, headers=OWNER).json()["corners"]["a"]
    assert (shown["problem"]["code"], shown["files"], shown["patch_sha256"]) == (code, [], None)
    for offered in {digest, sha256(original + b"\n").hexdigest()}:
        answer = client.post(client.path + "/review", headers=OWNER,
                             json={"corner": "a", "review": 0, "ruling": "allowed", "patch_sha256": offered})
        assert (answer.status_code, answer.json()["error"]["code"]) == (409, code)
    assert client.get(client.path).json()["status"] == "grading"
    assert client.get(client.private, headers=OWNER).json()["rulings"] == []
    ended = client.post(client.path + "/no-contest", headers=OWNER, json={"reason": "The patch is gone."})
    assert ended.json()["status"] == "no_contest"


@pytest.fixture
def both(tmp_path, waiting):
    """A fight in which both fixes also changed a visible test."""
    folder = tmp_path / "both"
    shutil.copytree(tmp_path / "review", folder)
    shutil.copyfile(folder / "patch-a.diff", folder / "patch-b.diff")
    database, _ = waiting
    database.folder = folder
    runner = RecordedRun(folder)
    assert database.import_replay(*runner.run(runner.fight_id))
    return database, runner.fight_id


def test_every_corner_needs_its_own_ruling(both):
    rule(*both, "a", 0, "allowed", None)
    fight, _ = load(*both)
    assert (fight["status"], fight["decision"], fight["corners"]["a"]["score"]) == ("grading", None, None)
    with pytest.raises(Problem, match="no longer needs"):
        rule(*both, "a", 0, "foul", None)
    rule(*both, "b", 0, "allowed", None)
    fight, _ = load(*both)
    assert fight["status"] == "finished" and fight["corners"]["a"]["score"]


def test_a_changed_patch_takes_back_the_ruling_that_was_made_for_it(both):
    database, fight_id = both
    rule(*both, "a", 0, "allowed", None)
    patch = database.folder / "patch-a.diff"
    patch.write_bytes(patch.read_bytes() + b"\n")
    with pytest.raises(Problem, match="no ruling counts"):
        rule(*both, "b", 0, "allowed", None)
    assert load(*both)[0]["status"] == "grading"


def test_the_code_scores_the_same_with_and_without_a_ruling(both, tmp_path):
    for key in "ab":
        rule(*both, key, 0, "allowed", None)
    fight, _ = load(*both)
    plain = tmp_path / "plain"
    shutil.copytree(tmp_path / "both", plain)
    for key in "ab":
        text = (plain / f"patch-{key}.diff").read_text()
        (plain / f"patch-{key}.diff").write_text(text[:text.index("diff --git a/tests/")])
    other, _ = RecordedRun(plain).run("f_plain")
    assert other["status"] == "finished"
    assert fight["decision"] == other["decision"]
    assert [fight["corners"][key]["score"] for key in "ab"] == [other["corners"][key]["score"] for key in "ab"]


def test_saved_rulings_and_digests_can_never_change(both):
    database, fight_id = both
    rule(*both, "a", 0, "allowed", None)
    for statement in ("UPDATE rulings SET ruling = 'foul'", "DELETE FROM rulings", "UPDATE fight_patches SET sha256 = printf('%064d', 0)",
                      "DELETE FROM fight_patches", "INSERT OR REPLACE INTO rulings SELECT * FROM rulings",
                      "INSERT OR REPLACE INTO fight_patches SELECT * FROM fight_patches",
                      "INSERT INTO rulings SELECT fight_id, 'b', review, code, ruling, note, printf('%064d', 0), ruled_at FROM rulings"):
        with pytest.raises(sqlite3.IntegrityError):
            with database.transaction(write=True) as db:
                db.execute(statement)


def test_nothing_can_finish_a_fight_that_still_waits(waiting):
    database, fight_id = waiting
    with pytest.raises(Problem, match="needs a ruling"):
        with database.transaction(write=True) as db:
            database.transition(db, fight_id, "finished", decision={"outcome": "win", "winner": "a"}, scoring_version=1)
    assert load(*waiting)[0]["status"] == "grading"


def test_a_ruling_cannot_pass_a_quarantine(waiting):
    database, fight_id = waiting
    with database.transaction(write=True) as db:
        database.hold_exports(db, fight_id)
    with pytest.raises(Problem, match="something private"):
        rule(*waiting, "a", 0, "allowed", None)
    with database.transaction() as db:
        assert db.execute("SELECT lifted_at FROM export_holds").fetchall()[0][0] is None


def test_an_unsafe_fight_has_nothing_to_rule_on(waiting, tmp_path):
    folder = tmp_path / "unsafe"
    shutil.copytree(tmp_path / "review", folder)
    with (folder / "patch-a.diff").open("a") as patch:
        patch.write("+sk-ant-" + "api03-" + "A1b2C3d4" * 6 + "\n")
    database, _ = waiting
    runner = RecordedRun(folder)
    fight, events = runner.run(runner.fight_id)
    assert (fight["status"], fight["no_contest_code"], fight["patches"]) == ("no_contest", "unsafe_output", {})
    assert not fight["corners"]["a"]["reviews"]
    assert database.import_replay(fight, events)
    database.folder = folder
    with pytest.raises(Problem, match="not waiting"):
        rule(database, runner.fight_id, "a", 0, "allowed", None)


def test_a_failed_fix_stays_invalid_and_is_not_asked_about(waiting, tmp_path):
    folder = tmp_path / "failed"
    shutil.copytree(tmp_path / "review", folder)
    (folder / "grade-a.json").write_text(
        '{"grade": "fail", "tests": 10, "not_passed": ["test_even_split"], "missing": []}')
    fight, _ = RecordedRun(folder).run("f_failed")
    assert (fight["status"], fight["decision"]["winner"], fight["corners"]["a"]["grade"]["valid"]) == ("finished", "b", False)
    assert fight["corners"]["a"]["reviews"]  # Kept as a note, but no ruling can change the result.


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
