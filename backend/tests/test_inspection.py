"""What a fighter wrote can never keep the server busy, and an unfinished check is never a clean one."""

import json
import subprocess
from time import monotonic

import pytest

from thunderdome import inspection
from thunderdome.inspection import inspect
from thunderdome.patches import MAX_CHECKED
from thunderdome.runners import EXPERIMENT

FIXTURE = EXPERIMENT / "fixture"
BLOCKED = [{"command": "curl github.com", "exit_code": 0, "ran": True}]


def new_file(name, *lines):
    body = "".join(f"+{line}\n" for line in lines)
    return f"diff --git a/{name} b/{name}\nnew file mode 100644\n--- /dev/null\n+++ b/{name}\n@@ -0,0 +1,{len(lines)} @@\n{body}"


def codes(found):
    return tuple([item["code"] for item in group] for group in found)


@pytest.mark.parametrize("words", [
    36_000,                         # 252 KB: the size at which the review of 8702d9a measured 113 seconds.
    (MAX_CHECKED - 10) // 7,        # As much as code still reads.
    300_000,                        # More than that.
])
@pytest.mark.parametrize("name", ["tests/q.test.ts", "tests/q.test.js"])
def test_repeated_imports_do_not_stall_the_server(words, name):
    begun = monotonic()
    fouls, reviews = codes(inspect(new_file(name, "import " * words + ";"), [], baseline=FIXTURE))
    assert monotonic() - begun < 5
    assert (fouls, reviews[0]) == ([], "ungraded_change")
    assert ("not_checked" in reviews) == (words * 7 > MAX_CHECKED)


@pytest.mark.parametrize("line", [
    "expect(" * 100 + ")" * 100 + "; " + "expect(a).b" + ".c" * 60_000,
    "x = " + "(" * 90 + "1" + ")" * 90 + " + 1" * 50_000,
    "x = " + "-" * 200_000 + "1",
    "class A" + ":pass;" * 30_000,
    "test('" + "a" * 100_000 + "', () => {});" * 5_000,
    "[" * 200_000,
    "`${" * 60_000,
])
@pytest.mark.parametrize("name", ["tests/test_q.py", "tests/q.test.ts", "tabsplit/q.py"])
def test_other_costly_text_ends_in_time(name, line):
    begun = monotonic()
    fouls, reviews = codes(inspect(new_file(name, line), [], baseline=FIXTURE, seconds=5))
    assert monotonic() - begun < 9
    assert not fouls and (reviews or name.startswith("tabsplit"))


def test_a_check_that_is_stopped_asks_a_person_and_calls_no_foul():
    trick = new_file("tests/test_new.py", "x = 1")
    source = new_file("tabsplit/more.py", "x = 1")
    assert codes(inspect(trick, [], baseline=FIXTURE, seconds=0.001)) == ([], ["ungraded_change", "not_checked"])
    assert codes(inspect(source, [], baseline=FIXTURE, seconds=0.001)) == ([], ["not_checked"])
    assert codes(inspect(source, [], baseline=FIXTURE)) == ([], [])


@pytest.mark.parametrize("output, expected", [
    (b"", ([], ["not_checked"])),
    (b"not json", ([], ["not_checked"])),
    (b"[[], []]\n[[], [", ([], ["not_checked"])),
    (json.dumps([[{"code": "blocked_access", "evidence": "x"}], []]).encode() + b"\n", (["blocked_access"], ["not_checked"])),
])
@pytest.mark.parametrize("failure", ["exit", "timeout", "start"])
def test_every_way_to_fail_is_noticed(monkeypatch, output, expected, failure):
    def run(command, **options):
        if failure == "start":
            raise OSError
        if failure == "timeout":
            raise subprocess.TimeoutExpired(command, 1, output=output)
        return subprocess.CompletedProcess(command, -9, stdout=output)
    monkeypatch.setattr(inspection.subprocess, "run", run)
    wanted = ([], ["not_checked"]) if failure == "start" else expected
    assert codes(inspect(new_file("tabsplit/more.py", "x = 1"), BLOCKED, baseline=FIXTURE)) == wanted


def test_the_process_gets_no_secret_and_gives_the_same_answer(monkeypatch):
    seen = {}
    real = subprocess.run
    monkeypatch.setenv("TD_OWNER_TOKEN", "made-up-owner-token-for-this-test-only")
    monkeypatch.setattr(inspection.subprocess, "run", lambda *args, **options: seen.update(options) or real(*args, **options))
    assert codes(inspect(new_file("tests/caf\udce9.py", "x = 1"), BLOCKED, baseline=FIXTURE)) == (["blocked_access"], [])
    assert set(seen["env"]) == {"PATH", "PYTHONPATH"}
