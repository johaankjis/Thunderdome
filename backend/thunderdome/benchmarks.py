"""Qualify a trusted local benchmark against the same original tests used by the grader."""
import argparse
import ast
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path, PurePosixPath

from .materials import FILE_NAME, copy_benchmark, load_folder
from .patches import graded, line_counts, parse_patch

TIMEOUT = 60
BLOCK_SOCKETS = """
import sys

def no_network(event, args):
    if event.startswith('socket.') or event in {
        'subprocess.Popen', 'os.system', 'os.exec', 'os.posix_spawn',
    }:
        raise PermissionError('Network and external commands are disabled for qualification')

sys.addaudithook(no_network)
"""
RUN_PYTEST = """
import sys
import pytest

raise SystemExit(pytest.main(sys.argv[1:]))
"""
GIT_APPLY = ["git", "apply", "--exclude=tests/*", "--exclude=pyproject.toml",
             "--exclude=conftest.py", "--exclude=*/conftest.py"]


def check_imports(fixture, hidden=None):
    modules = {path.stem if path.is_file() else path.name for path in fixture.iterdir()
               if path.is_dir() or path.suffix == ".py"}
    allowed = sys.stdlib_module_names | modules | {"pytest"}
    for folder in (fixture, hidden) if hidden else (fixture,):
        for path in folder.rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.Import):
                    names = [part.name for part in node.names]
                elif isinstance(node, ast.ImportFrom) and not node.level:
                    names = [node.module]
                else:
                    continue
                if any(name.split(".")[0] not in allowed for name in names):
                    raise ValueError("An import is outside the standard library, pytest and the project")


def warning_for(report, changes, fixture):
    terms = set()
    for change in changes:
        for name in (change.old, change.new):
            if name:
                terms.update((name, PurePosixPath(name).name))
        if change.old and change.old.endswith(".py") and (fixture / change.old).is_file():
            tree = ast.parse((fixture / change.old).read_text())
            terms.update(node.name for node in ast.walk(tree)
                         if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)))
        for line in (*change.lines("+"), *change.lines("-")):
            terms.update(re.findall(r"\b(?:[A-Za-z][A-Za-z0-9]*_\w+|[A-Za-z][A-Za-z0-9]*(?=\())\b", line))
    if any(re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", report, re.I) for term in terms):
        return ["BUG.md appears to name a file or implementation detail from the fix"]
    return []


def run(command, directory, env):
    with subprocess.Popen(command, cwd=directory, env=env, start_new_session=True,
                          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as process:
        try:
            return process.wait(timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            raise ValueError("Qualification command exceeded its time limit") from None


def observations(root, bug, phase, command, env):
    project = root / "project"
    home = root / "home"
    home.mkdir()
    env = {**env, "HOME": str(home), "TMPDIR": str(root)}
    shutil.copytree(bug.fixture, project)
    if phase != "visible":
        for test in (bug.folder / "hidden").glob("test_*.py"):
            shutil.copyfile(test, project / "tests" / test.name)
    if phase == "fixed":
        if run([*GIT_APPLY, str(bug.folder / "reference.patch")], project, env):
            raise ValueError("Reference patch does not apply with git apply")
        check_imports(project)

    junit = root / "pytest.xml"
    code = run([*command, "-q", "-c", "pyproject.toml", "-p", "no:cacheprovider",
                f"--junitxml={junit}", "tests"], project, env)
    if code not in (0, 1):
        raise ValueError("Pytest did not run to completion")
    expected = bug.visible if phase == "visible" else bug.visible | bug.hidden
    try:
        cases = [(case.attrib["classname"].rsplit(".", 1)[-1], case.attrib["name"],
                  tuple(child.tag for child in case if child.tag in {"failure", "error", "skipped"}))
                 for case in ET.parse(junit).iter("testcase")]
    except (ET.ParseError, OSError, KeyError):
        raise ValueError("Pytest did not produce a usable test report") from None
    actual = Counter((module, name.split("[", 1)[0]) for module, name, _ in cases)
    wanted = {(module, name): count for name, (module, count) in expected.items()}
    if actual != wanted or len({(module, name) for module, name, _ in cases}) != len(cases):
        raise ValueError("Pytest cases do not match the top-level test inventory")
    failed = [name.split("[", 1)[0] for _, name, status in cases if status]
    if any(status not in ((), ("failure",)) for _, _, status in cases):
        raise ValueError("Every test must run without skips or errors")
    if phase == "hidden":
        if code != 1 or not failed or any(name not in bug.hidden for name in failed):
            raise ValueError("Before the fix, visible tests must pass and at least one hidden test must fail")
    elif code or failed:
        raise ValueError(f"Tests must all pass in the {phase} phase")
    return sorted(cases)


def qualify(folder, report):
    bug = load_folder(folder, local=True)
    with tempfile.TemporaryDirectory(prefix="td-qualify-") as work:
        root = Path(work)
        copy_benchmark(bug, root / folder.name)
        bug = load_folder(root / folder.name, local=True)
        check_imports(bug.fixture, bug.folder / "hidden")
        changes = parse_patch((bug.folder / "reference.patch").read_text())
        if (not changes or not sum(line_counts(changes)) or any(not graded(change) or change.unsupported
                                                               for change in changes)):
            raise ValueError("Reference patch must only change graded source files")
        if any(not FILE_NAME.fullmatch(part) for change in changes for name in (change.old, change.new)
               if name is not None for part in name.split("/")):
            raise ValueError("Reference patch has an invalid source path")
        report["warnings"] = warning_for(bug.bug["report"], changes, bug.fixture)
        env = {"PATH": os.defpath, "HOME": str(root), "LANG": "C.UTF-8",
               "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1", "PYTHONDONTWRITEBYTECODE": "1",
               "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CEILING_DIRECTORIES": str(root)}
        isolated = shutil.which("unshare", path=env["PATH"]) and run(["unshare", "-rn", "true"], root, env) == 0
        report["network"] = "unshare -rn" if isolated else "pytest socket blocker"
        prefix = ["unshare", "-rn"] if isolated else []
        command = [*prefix, sys.executable, "-I", "-B", "-c", ("" if isolated else BLOCK_SOCKETS) + RUN_PYTEST]
        for phase in ("visible", "hidden", "fixed"):
            first = None
            for attempt in range(3):
                with tempfile.TemporaryDirectory(dir=root) as fresh:
                    cases = observations(Path(fresh), bug, phase, command, env)
                if first is not None and cases != first:
                    raise ValueError(f"The {phase} test results differ across attempts")
                first = cases
            report["phases"][phase] = {"runs": 3, "cases": len(first),
                                       "failed": sum(bool(status) for _, _, status in first)}
        report["materials_sha256"] = bug.sha256


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("qualify",))
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    report = {"qualified": False, "network": None, "phases": {}, "errors": [], "warnings": []}
    try:
        qualify(args.folder.absolute(), report)
    except (ValueError, SyntaxError, OSError, RuntimeError) as error:
        message = str(error) if type(error) is ValueError else type(error).__name__
        report["errors"].append(message)
    else:
        report["qualified"] = True
    print(json.dumps(report, sort_keys=True))
    return 0 if report["qualified"] else 1


if __name__ == "__main__":
    sys.exit(main())
