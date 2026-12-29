import json
import shutil

import pytest

from thunderdome.log_events import claude_events, codex_events, merge_corners
from thunderdome.runners import RecordedRun, import_recording
from thunderdome.storage import Database, event
from .conftest import EXAMPLES


def write_json(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")


def replay(database, fight_id):
    with database.transaction() as db:
        return {"fight": database.fight(db, fight_id), "events": database.events(db, fight_id)}


def test_import_idempotence_and_kind_rules(tmp_path, contract):
    database = Database(tmp_path / "records.sqlite")
    database.initialize()
    source = EXAMPLES / "run-standin"
    sample = RecordedRun(source, official=True)
    assert import_recording(database, sample, sample.fight_id)
    standin = contract("Replay", replay(database, sample.fight_id))
    assert standin["fight"]["kind"] == "sample"
    assert standin["fight"]["corners"]["a"]["tool_name"] == "Sample Tool A"
    assert standin["fight"]["corners"]["b"]["tool"] == "sample-b"

    for name, official in (("real_experiment", False), ("real_official", True)):
        folder = tmp_path / name
        shutil.copytree(source, folder)
        write_json(folder / "meta.json", {"mode": "real", "limit_s": 60})
        result = json.loads((folder / "result.json").read_text())
        result["official"] = True
        result["b"]["models_requested"] = ["model-2026-12"]
        result["b"]["model_selected"] = None
        write_json(folder / "result.json", result)
        (folder / "version-a.txt").write_text("2.1.10 (Claude Code)\n")
        (folder / "version-b.txt").write_text("codex-cli 0.99.0\n")
        runner = RecordedRun(folder, official=official)
        assert import_recording(database, runner, runner.fight_id)
        data = contract("Replay", replay(database, runner.fight_id))
        fight = data["fight"]
        assert fight["id"] == f"f_{name}"
        assert fight["kind"] == ("official" if official else "experiment")
        assert fight["decision"]["outcome"] == ("win" if official else "unscored")
        assert fight["scoring_version"] == (1 if official else None)
        a, b = fight["corners"].values()
        assert (a["tool"], a["version"], a["model_source"]) == ("claude", "2.1.10", "confirmed")
        assert (b["tool_name"], b["version"], b["model"], b["model_source"]) == (
            "Codex", "0.99.0", "model-2026-12", "requested",
        )
        assert a["score"] is b["score"] is None
        assert a["time_ms"] == 12000 and a["lines_changed"] == 4
        assert b["grade"]["hidden"] == {"passed": 1, "total": 5}
        (folder / "result.json").unlink()
        assert not import_recording(database, RecordedRun(folder, official=not official), runner.fight_id)
        assert replay(database, runner.fight_id) == data


def test_early_no_contest(tmp_path, contract):
    directory = tmp_path / "early"
    directory.mkdir()
    write_json(directory / "meta.json", {"mode": "real", "limit_s": 600})
    write_json(directory / "result.json", {
        "outcome": "no contest",
        "no_contest_reasons": ["setup failed", "path /home/" + "fighter/work"],
    })
    database = Database(tmp_path / "records.sqlite")
    database.initialize()
    runner = RecordedRun(directory, official=True)
    assert import_recording(database, runner, runner.fight_id)
    data = contract("Replay", replay(database, runner.fight_id))
    fight = data["fight"]
    assert fight["status"] == "no_contest"
    assert fight["decision"] is None
    assert fight["started_at"] is fight["ended_at"] is None
    assert fight["no_contest_reason"] == "setup failed; path [redacted home]"
    assert all(c["grade"] is None and c["time_ms"] is None for c in fight["corners"].values())
    assert [e["type"] for e in data["events"]] == ["no_contest"]  # The bell never rang.


@pytest.mark.parametrize("contents", (None, "{", '{"grade":"pass","tests":1,"not_passed":[],"missing":[]}'))
def test_bad_grade_file_is_a_no_contest(tmp_path, contents, contract):
    folder = tmp_path / "bad_report"
    shutil.copytree(EXAMPLES / "run-standin", folder)
    report = folder / "grade-a.json"
    if contents is None:
        report.unlink()
    else:
        report.write_text(contents)
    runner = RecordedRun(folder)
    fight, events = runner.run(runner.fight_id)
    assert (fight["status"], fight["no_contest_code"], fight["decision"]) == ("no_contest", "grading_failed", None)
    assert fight["corners"]["a"]["grade"] is None
    for i, entry in enumerate(events, 1):
        contract("Event", {**entry, "id": i, "fight_id": runner.fight_id})


def test_claude_completion_times_and_commands():
    log = [
        {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": "first", "name": "Read", "input": {"file_path": "/project/x.py"}},
            {"type": "tool_use", "id": "second", "name": "Bash", "input": {"command": "python -m pytest -q"}},
            {"type": "tool_use", "id": "unfinished", "name": "Bash", "input": {"command": "pytest"}},
            {"type": "text", "text": "Ready"},
        ]}},
        {"type": "user", "timestamp": "1970-01-01T00:00:00Z", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "first", "content": "SAMPLE FILE CONTENTS"},
        ]}},
        {"type": "user", "timestamp": "1970-01-01T00:00:09Z", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "second", "content": "2 failed, 8 passed in 0.25s"},
        ]}, "toolUseResult": {"exitCode": 1}},
    ]
    events = list(claude_events(log, "a", "/project", 500, 1000, 9000))
    assert [(event["type"], event["t_ms"]) for event in events] == [
        ("file_read", None), ("command", 8500), ("test_run", 8500), ("command", None), ("message", None),
    ]
    assert events[0]["data"]["path"] == "x.py"
    assert events[1]["data"]["exit_code"] == 1
    assert events[2]["data"] == {"passed": 8, "failed": 2}


def test_codex_completed_command_only_and_own_command_line():
    def command(identifier, command, *, complete=True):
        return {
            "type": "item.completed" if complete else "item.started",
            "item": {"id": identifier, "type": "command_execution", "command": command,
                     "aggregated_output": "3 passed in 0.05s", "exit_code": 0},
        }
    events = list(codex_events([
        command("one", "/bin/bash -lc 'echo pytest'"),
        command("two", "cat pytest.log"),
        command("three", "pytest", complete=False),
        command("four", "cd /project && .venv/bin/python -m pytest"),
    ], "b", "/project"))
    assert len([e for e in events if e["type"] == "test_run"]) == 1
    assert events[0]["data"]["command"] == "echo pytest"
    assert all(e["t_ms"] is None for e in events)


def test_merge_keeps_sequences_and_known_times():
    def item(corner, value):
        return event("message", {"message": str(value)}, corner, value)
    a = [item("a", time) for time in (None, 5, 20)]
    b = [item("b", time) for time in (None, 10, None, 15)]
    merged = list(merge_corners([a, b]))
    assert [e for e in merged if e["corner"] == "a"] == a
    assert [e for e in merged if e["corner"] == "b"] == b
    assert [e["t_ms"] for e in merged if e["t_ms"] is not None] == [5, 10, 15, 20]


def test_both_corners_are_timed_from_the_same_bell(tmp_path):
    write_json(tmp_path / "meta.json", {"mode": "real", "limit_s": 60})
    write_json(tmp_path / "result.json", {"outcome": "no contest"})
    write_json(tmp_path / "time-a.json", {"start_ms": 1000, "ms": 3000, "exit": 0, "timed_out": False})
    write_json(tmp_path / "time-b.json", {"start_ms": 1500, "ms": 2500, "exit": 0, "timed_out": False})
    fight, events = RecordedRun(tmp_path).run("f_clock")
    assert [(e["corner"], e["t_ms"]) for e in events if e["type"] == "finished"] == [("a", 3000), ("b", 3000)]
    assert [corner["time_ms"] for corner in fight["corners"].values()] == [3000, 2500]


@pytest.mark.parametrize(("corner", "expected"), [("a", "no_contest"), ("b", "finished")])
def test_only_a_valid_fix_needs_a_recorded_time(tmp_path, corner, expected):
    folder = tmp_path / "run"
    shutil.copytree(EXAMPLES / "run-standin", folder)  # The fix of A is valid and the fix of B is not.
    path = folder / f"time-{corner}.json"
    timing = json.loads(path.read_text())
    write_json(path, {**timing, "ms": None})
    result = json.loads((folder / "result.json").read_text())
    write_json(folder / "result.json", {**result, corner: {k: v for k, v in result[corner].items() if k != "ms"}})
    fight, _ = RecordedRun(folder).run("f_time")
    assert fight["corners"]["a"]["grade"]["valid"] and not fight["corners"]["b"]["grade"]["valid"]
    assert fight["corners"][corner]["time_ms"] is None
    assert fight["status"] == expected


def test_submillisecond_timestamp_after_end_is_unknown():
    from thunderdome.log_events import relative_time

    assert relative_time("1970-01-01T00:00:01.999999Z", 1000, 1000, 1000) == 999
    assert relative_time("1970-01-01T00:00:02.000Z", 1000, 1000, 1000) == 1000
    assert relative_time("1970-01-01T00:00:02.000999Z", 1000, 1000, 1000) is None


def test_out_of_range_start_does_not_override_the_bell(tmp_path):
    write_json(tmp_path / "meta.json", {"mode": "real", "limit_s": 60})
    write_json(tmp_path / "result.json", {"outcome": "no contest"})
    write_json(tmp_path / "time-a.json", {"start_ms": -(2**63), "ms": 3000, "exit": 0})
    write_json(tmp_path / "time-b.json", {"start_ms": 1500, "ms": 2500, "exit": 0})
    fight, events = RecordedRun(tmp_path).run("f_clock")
    assert fight["started_at"] == "1970-01-01T00:00:01.500Z"
    assert [item["t_ms"] for item in events if item["type"] == "finished"] == [2500, None]


def test_official_import_cli_refuses_tabsplit(monkeypatch, capsys):
    from thunderdome.import_run import main

    monkeypatch.setattr("sys.argv", ["import_run", str(EXAMPLES / "run-standin"), "--official"])
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 1
    assert "hidden tests are in this repository" in capsys.readouterr().err
