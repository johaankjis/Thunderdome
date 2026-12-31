import json

import pytest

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
    ("message", {}, "Wrote a message"),
    ("file_read", {"action": "search", "path": None}, "Searched the project"),
    ("file_read", {"action": "search", "path": "."}, "Searched the project"),
    ("file_read", {"action": "read", "path": None}, "Read a file"),
    ("file_edit", {"paths": [], "other_files": 1}, "Edited a file"),
    ("file_edit", {"paths": [], "other_files": 3}, "Edited 3 files"),
    ("file_edit", {"paths": ["a", "b"], "other_files": 2}, "Edited a, b and 2 other files"),
    ("command", {"programs": ["ls"], "exit_code": None}, "Command: ls"),
    ("command", {"programs": ["other"], "exit_code": 2}, "Ran a command (exit 2)"),
    ("command", {"programs": ["cd", "other", "pytest"], "exit_code": 0}, "Ran cd, pytest and another command (exit 0)"),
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


def test_long_lines_are_shortened():
    assert len(describe("no_contest", {"reason": "x" * 5000})) == LONGEST
