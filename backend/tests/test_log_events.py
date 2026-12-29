from time import perf_counter

import pytest

from thunderdome.log_events import command_events, relative_time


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
