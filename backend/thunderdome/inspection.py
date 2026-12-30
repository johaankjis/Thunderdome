"""Look for fouls in a process of its own, with a hard limit on time and memory.

Fighters choose what is in a fix. However slow it is to read, it can cost the server only a few seconds, and then a
person looks at it. The process gets no login, no token and none of the server's settings, and it runs nothing of the fix.
"""
import json
import os
import resource
import subprocess
import sys
from pathlib import Path

from .patches import NOT_CHECKED, inspect_commands, inspect_fix, needs_person, parse_patch

BACKEND = Path(__file__).resolve().parents[1]
SECONDS = 10
MEMORY = 1024 ** 3


def inspect(patch, commands, *, baseline, hidden_failed=None, own_suite=None, seconds=SECONDS):
    """inspect_fix for a patch in text form. A check that does not finish asks a person, and never calls a foul."""
    changes = parse_patch(patch)
    if not changes and not commands:
        return inspect_fix([], [], baseline=baseline, own_suite=own_suite)
    question = json.dumps({"patch": patch, "commands": commands, "baseline": str(baseline), "hidden_failed": hidden_failed,
                           "own_suite": None if own_suite is None else sorted(own_suite), "seconds": seconds})
    try:
        output = subprocess.run(
            [sys.executable, "-B", "-m", "thunderdome.inspection"], input=question.encode(), stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, timeout=seconds, cwd=BACKEND, env={"PATH": os.defpath, "PYTHONPATH": str(BACKEND)}).stdout
    except subprocess.TimeoutExpired as stopped:
        output = stopped.stdout or b""
    except OSError:
        output = b""
    answers = []
    for line in output.splitlines():
        try:
            answers.append(json.loads(line))
        except ValueError:
            break  # It was stopped in the middle of a line.
    if len(answers) == 2:
        return answers[1]
    # What the commands showed was settled before the fix was read. The names of the files are always known.
    fouls, reviews = answers[0] if answers else ([], [])
    return fouls, [*filter(None, [needs_person(changes)]), *reviews, NOT_CHECKED]


def main():
    question = json.load(sys.stdin)
    seconds = max(1, int(question["seconds"]))
    resource.setrlimit(resource.RLIMIT_CPU, (seconds, seconds + 1))
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    print(json.dumps(inspect_commands(question["commands"])), flush=True)
    own_suite = question["own_suite"]
    print(json.dumps(inspect_fix(
        parse_patch(question["patch"]), question["commands"], baseline=Path(question["baseline"]),
        hidden_failed=question["hidden_failed"], own_suite=None if own_suite is None else set(own_suite))), flush=True)


if __name__ == "__main__":
    main()
