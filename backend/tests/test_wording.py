import json

import pytest

from thunderdome.runners import RecordedRun
from thunderdome.wording import LONGEST, clock, describe

from .conftest import EXAMPLES

SAMPLES = [
    entry for path in sorted(EXAMPLES.glob("replay-*.json"))
    for entry in json.loads(path.read_text())["events"]
]


@pytest.mark.parametrize("entry", SAMPLES, ids=lambda e: f"{e['fight_id']}-{e['id']}")
def test_wording_matches_the_contract_samples(entry):
    assert describe(entry["type"], entry["data"]) == entry["text"]


@pytest.mark.parametrize("kind, data, text", (
    ("message", {"message": "First line.\n\nSecond  line."}, "First line. Second line."),
    ("message", {"message": " \n"}, "No text recorded"),
    ("file_read", {"action": "search", "path": None}, "Searched the project"),
    ("file_read", {"action": "search", "path": "."}, "Searched the project"),
    ("file_read", {"action": "read", "path": None}, "Read a file"),
    ("file_edit", {"paths": []}, "Edited a file"),
    ("command", {"command": "ls", "exit_code": None}, "Ran ls"),
    ("timeout", {"time_ms": 600000, "exit_code": 124}, "Ran out of time after 10:00.0"),
))
def test_wording_edges(kind, data, text):
    assert describe(kind, data) == text


@pytest.mark.parametrize("reasons, start", (
    (["foul"], "The fix does not count because a foul was called: 5 of 5"),
    (["no_test_report", "hidden_tests_failed"], "The fix does not count because there is no usable test report: 5 of 5"),
    (["visible_tests_failed"], "The fix does not work: 5 of 5"),
))
def test_grade_wording(reasons, start):
    count = {"passed": 5, "total": 5}
    data = {"valid": False, "visible": count, "hidden": count, "invalid_reasons": reasons}
    assert describe("grade", data).startswith(start)


def test_clock_rounds_to_tenths():
    assert [clock(ms) for ms in (0, 2149, 2150, 59950, 200000)] == ["0:00.0", "0:02.1", "0:02.2", "1:00.0", "3:20.0"]


def test_long_lines_are_shortened_and_keep_the_exit_code():
    assert len(describe("message", {"message": "x" * 5000})) == LONGEST
    line = describe("command", {"command": "x" * 5000, "exit_code": 1})
    assert len(line) <= LONGEST and line.endswith("… (exit 1)")


def test_secret_is_redacted_before_the_line_is_shortened(tmp_path):
    secret = "sk-ant-" + "q" * 40
    (tmp_path / "meta.json").write_text('{"mode": "real", "limit_s": 60}')
    (tmp_path / "result.json").write_text('{"outcome": "no contest"}')
    words = "word " * 54 + secret
    (tmp_path / "events-b.jsonl").write_text(json.dumps(
        {"type": "item.completed", "item": {"id": "1", "type": "agent_message", "text": words}}))
    _, events = RecordedRun(tmp_path).run("f_secret")
    spoken = next(e for e in events if e["type"] == "message")
    assert "sk-ant" not in json.dumps(spoken) and "qq" not in json.dumps(spoken)
