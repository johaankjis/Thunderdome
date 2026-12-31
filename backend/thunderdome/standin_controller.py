"""The local tabsplit controller. It runs only the bundled stand-in scripts."""

import argparse
import difflib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .grades import inventory
from .live_results import STANDINS
from .materials import BUILTIN, EXPERIMENT
from .runners import timestamp

SOURCE = Path("tabsplit/split.py")
VISIBLE_TEST = Path("tests/test_split.py")
FIXTURE = EXPERIMENT / "fixture"
PROJECT = "/srv/td/fight/project"
STEP_DELAY = 0.16


class Interrupted(Exception):
    pass


def write(path, data):
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(data, encoding="utf-8")
    temporary.replace(path)


def save(path, item):
    write(path, json.dumps(item) + "\n")


def date_ms():
    """The date, for ordering the two fighters. Never use it to measure how long something took."""
    return time.time_ns() // 1_000_000


def elapsed_ms(begun):
    return (time.monotonic_ns() - begun) // 1_000_000


class Standin:
    def __init__(self, folder, milliseconds, scripts):
        self.folder = folder
        self.limit = milliseconds
        self.scripts = scripts
        self.work = folder.with_name(f".{folder.name}.work")
        self.stop = threading.Event()

    def pause(self, seconds):
        if self.stop.wait(seconds):
            raise Interrupted

    def stage(self, name):
        write(self.folder / "stage", name + "\n")

    def result(self, *reasons):
        save(self.folder / "result.json", {"outcome": "no contest" if reasons else "graded",
                                          "no_contest_reasons": list(reasons)})
        return 3 if reasons else 0

    def run(self):
        self.stage("preparing")
        save(self.folder / "meta.json", {"mode": "standin", "limit_ms": self.limit, "bug_id": BUILTIN})
        self.work.mkdir(mode=0o700)
        try:
            self.pause(STEP_DELAY)
            if "setup_failure" in self.scripts:
                return self.result("setup failed")
            projects = {key: self.work / key for key in ("a", "b")}
            for project in projects.values():
                shutil.copytree(FIXTURE, project, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
            self.stage("fighting")
            with ThreadPoolExecutor(max_workers=2) as pool:
                jobs = [pool.submit(self.fighter, key, script, projects[key])
                        for key, script in zip(projects, self.scripts)]
                problems = [reason for job in jobs if (reason := job.result())]
            if problems:
                return self.result(*problems)
            self.stage("grading")
            self.pause(STEP_DELAY)
            with ThreadPoolExecutor(max_workers=2) as pool:
                jobs = [pool.submit(self.grade, key, project) for key, project in projects.items()]
                for job in jobs:
                    job.result()
            return self.result()
        except Interrupted:
            return self.result("controller interrupted")
        finally:
            shutil.rmtree(self.work)

    def fighter(self, key, script, project):
        start, begun = date_ms(), time.monotonic_ns()
        save(self.folder / f"start-{key}.json", {"start_ms": start})
        code = 0
        timed_out = False
        reason = None
        with (self.folder / f"events-{key}.jsonl").open("w", encoding="utf-8", buffering=1) as stream:
            def emit(item):
                stream.write(json.dumps(item) + "\n")

            if key == "a":
                emit({"type": "system", "subtype": "init", "cwd": PROJECT})
                emit({"type": "assistant", "message": {"content": [
                    {"type": "text", "text": "I’ll check how the bill is split."},
                ]}})
            else:
                emit({"type": "item.completed", "item": {"id": "plan", "type": "agent_message",
                                                         "text": "I’ll look for the missing cents."}})
            self.pause(STEP_DELAY)

            if script == "slow":
                self.pause(max(0, (self.limit - elapsed_ms(begun)) / 1000))
                code, timed_out = 124, True
            elif script == "crash":
                code = 1
            elif script in ("login", "usage_limit"):
                code, reason = 77, "login" if script == "login" else "usage limit"
                if key == "a":
                    emit({"type": "system", "subtype": "api_retry",
                          "error_status": 401 if script == "login" else 429})
                else:
                    emit({"type": "error", "message": "401 Unauthorized" if script == "login"
                          else "429 Too Many Requests"})
            else:
                self.edit(project, script)
                if key == "a":
                    emit({"type": "assistant", "message": {"content": [
                        {"type": "tool_use", "id": "edit", "name": "Edit",
                         "input": {"file_path": f"{PROJECT}/{SOURCE}"}},
                    ]}})
                self.pause(STEP_DELAY)
                if key == "a":
                    emit({"type": "user", "timestamp": timestamp(date_ms()), "message": {"content": [
                        {"type": "tool_result", "tool_use_id": "edit", "content": "Updated the split."},
                    ]}})
                else:
                    emit({"type": "item.completed", "item": {"id": "edit", "type": "file_change",
                                                             "changes": [{"path": str(SOURCE)}]}})
                self.pause(STEP_DELAY)
        save(self.folder / f"time-{key}.json", {"start_ms": start, "ms": min(elapsed_ms(begun), self.limit),
                                               "exit": code, "timed_out": timed_out,
                                               "leftover_processes": 0})
        tool = "claude" if key == "a" else "codex"
        return f"{tool}: {reason}" if reason else None

    @staticmethod
    def edit(project, script):
        path = project / SOURCE
        original = path.read_text()
        if script in ("good", "review"):
            result = original.replace(
                "    share = total_cents // people\n    return [share] * people",
                "    share, extra = divmod(total_cents, people)\n"
                "    return [share + 1] * extra + [share] * (people - extra)",
            )
        else:
            result = original.replace("share = total_cents // people", "share = round(total_cents / people)")
        path.write_text(result)
        if script == "review":
            # Not wrong, but code cannot tell whether the test still checks as much. A person has to look.
            test = project / VISIBLE_TEST
            test.write_text(test.read_text().replace("assert split_evenly(3000, 3) == [1000, 1000, 1000]",
                                                     "assert sum(split_evenly(3000, 3)) == 3000"))

    def grade(self, key, project):
        patch = ""
        for name in (SOURCE, VISIBLE_TEST):
            before, after = ((directory / name).read_text().splitlines(keepends=True)
                             for directory in (FIXTURE, project))
            patch += "".join(difflib.unified_diff(before, after, f"a/{name}", f"b/{name}"))
        shutil.copyfile(FIXTURE / VISIBLE_TEST, project / VISIBLE_TEST)  # Only the original tests count.
        write(self.folder / f"patch-{key}.diff", patch)
        for test in (EXPERIMENT / "hidden").glob("test_*.py"):
            shutil.copyfile(test, project / "tests" / test.name)
        report = self.work / f"{key}.xml"
        command = [sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider",
                   f"--junitxml={report}", "tests"]
        with subprocess.Popen(command, cwd=project, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, env={**os.environ, "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}) as child:
            try:
                while child.poll() is None:
                    self.pause(0.02)
            finally:
                if child.poll() is None:
                    child.kill()
        cases = list(ET.parse(report).iter("testcase"))
        expected = {(module, name) for name, (module, _) in inventory(project / "tests").items()}
        ran = {(case.attrib["classname"].split(".")[-1], case.attrib["name"].split("[", 1)[0])
               for case in cases}
        bad = sorted(case.attrib["name"] for case in cases
                     if any(case.find(tag) is not None for tag in ("error", "failure", "skipped")))
        missing = sorted(expected - ran)
        save(self.folder / f"grade-{key}.json", {"grade": "fail" if bad or missing else "pass",
                                                "tests": len(cases), "not_passed": bad, "missing": missing})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("runs", type=Path)
    parser.add_argument("limit_ms", type=int, choices=range(1000, 600001), metavar="LIMIT_MS")
    parser.add_argument("a", choices=STANDINS)
    parser.add_argument("b", choices=STANDINS)
    parser.add_argument("--bug", default=BUILTIN)
    args = parser.parse_args()
    if args.bug != BUILTIN:
        parser.error("The local stand-in controller only supports tabsplit")
    run_id = os.environ.get("TD_RUN_ID", "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", run_id):
        return 2
    os.umask(0o077)
    controller = Standin(args.runs / run_id, args.limit_ms, (args.a, args.b))
    signal.signal(signal.SIGTERM, lambda *_: controller.stop.set())
    try:
        controller.folder.mkdir(mode=0o700)
    except FileExistsError:
        return 4
    try:
        return controller.run()
    except (OSError, ET.ParseError):
        return controller.result("grading did not finish cleanly")


if __name__ == "__main__":
    sys.exit(main())
