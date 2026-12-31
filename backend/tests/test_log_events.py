import json
from time import perf_counter

import pytest

from thunderdome.live_events import LiveEvents
from thunderdome.log_events import claude_events, command_events, relative_time


def test_run(output):
    return [e["data"] for e in command_events("pytest", 0, output, True, "/x", "a") if e["type"] == "test_run"]


@pytest.mark.parametrize("line", ["2 passed, 1 failed in 0.03s", "==== 1 failed, 2 passed in 61.20s (0:01:01) ====",
                                  "  2 passed, 1 failed in 3s  ",
                                  "1 failed, 2 passed, 1 warning in 0.04s", "1 failed, 2 passed, 3 warnings in 0.04s"])
def test_summary(line):
    assert test_run(f"collected 3 items\n\n...\n{line}\n") == [{"passed": 2, "failed": 1}]


test_run.__test__ = False


@pytest.mark.parametrize("piece", ["\n", " ", "=", "1 passed, ", "1 passed\n", "= \n"])
def test_summary_scan_is_linear(piece):
    start = perf_counter()
    assert test_run(piece * 200_000 + "x") == []
    assert perf_counter() - start < 2


def test_time_past_microseconds_is_not_trusted():
    assert relative_time("1970-01-01T00:00:01.001Z", 1000, 1000, 1) == 1
    assert relative_time("1970-01-01T00:00:01.0010001Z", 1000, 1000, 1) is None


def claude_step_lines(key, tool, args, time):
    return [{"type": "assistant", "message": {"content": [{"type": "tool_use", "id": key, "name": tool, "input": args}]}},
            {"type": "user", "timestamp": time, "message": {"content": [{"type": "tool_result", "tool_use_id": key, "content": "ok"}]}}]


@pytest.mark.parametrize("name", ["file_path", "path"])
def test_an_edit_keeps_its_file_whatever_the_tool_calls_it(name):
    log = claude_step_lines("x", "Edit", {name: "/srv/td/fight/project/app/x.py"}, "1970-01-01T00:00:02.000Z")
    assert [step["data"] for step in claude_events(log, "a", None, 1000, 1000, 5000)] == [{"paths": ["app/x.py"]}]


def test_both_tools_are_shown_live_while_they_still_run(tmp_path):
    """Claude Code logs times and Codex does not. Neither may look idle until it stops."""
    def write(name, items):
        with (tmp_path / name).open("a") as log:
            log.writelines(json.dumps(item) + "\n" for item in items)

    live = LiveEvents(tmp_path, "real", 60000)
    for key in "ab":
        write(f"start-{key}.json", [{"start_ms": 1000}])

    def publish(*, final=False):
        live.refresh(final=final)
        timings = live.timings()
        live.read_starts(timings)
        live.opening_ms = 1000
        return [(step["corner"], step["type"], step["t_ms"]) for step in live.drain(timings, final=final)]

    command = {"id": "c", "type": "command_execution", "command": "rg x", "aggregated_output": "", "exit_code": None}
    write("events-a.jsonl", claude_step_lines("x", "Read", {"file_path": "tabsplit/split.py"}, "1970-01-01T00:00:03.000Z"))
    write("events-b.jsonl", [{"type": "item.started", "item": command}])
    assert publish() == [("a", "file_read", 2000)]
    write("events-b.jsonl", [{"type": "item.completed", "item": command | {"exit_code": 0}}])
    assert publish() == [("b", "command", None)]
    # A time after the limit is not trusted, and one step is never sent twice.
    write("events-a.jsonl", claude_step_lines("y", "Read", {"file_path": "tabsplit/split.py"}, "1970-01-01T00:02:00.000Z"))
    assert publish() == [("a", "file_read", None)]
    write("time-a.json", [{"start_ms": 1000, "ms": 2500}])
    assert publish(final=True) == []
