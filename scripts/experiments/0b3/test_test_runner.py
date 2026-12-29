"""The shared `pytest` command and Claude's Bash guard, tested locally without systemd or a Sprite."""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

HERE = pathlib.Path(__file__).parent
sys.dont_write_bytecode = True


def load(name):
    loader = importlib.machinery.SourceFileLoader(name.replace("-", "_"), str(HERE / "setup" / name))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module


class Runner(unittest.TestCase):
    def setUp(self):
        self.root = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.daemon, self.client = load("td-testd"), load("pytest")
        for name in ("project", "testbox", "testout"):
            (self.root / name).mkdir()
        for module in (self.daemon, self.client):
            module.REQUESTS, module.RESULTS = self.root / "testbox", self.root / "testout"
        self.daemon.PROJECT, self.daemon.WORK = self.root / "project", self.root / "work"
        # Without systemd, run the inner command directly in the copy. The sandbox flags are checked below.
        venv = HERE.parents[2] / ".tools/venv/bin"
        self.real_box = self.daemon.BOX
        self.daemon.BOX = ["env", "-C", str(self.root / "work"), f"PATH={venv}:/usr/bin:/bin"]
        self.daemon.AS_FIGHTER = {}
        patch.object(self.daemon.shutil, "chown").start()
        self.addCleanup(patch.stopall)
        shutil.copytree(HERE / "fixture", self.root / "project", dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__"))

    def serve(self):
        folder = os.open(self.root / "testbox", os.O_RDONLY)
        try:
            for name in os.listdir(folder):
                if match := self.daemon.NAME.fullmatch(name):
                    self.daemon.answer(folder, name, match[1])
        finally:
            os.close(folder)

    def ask(self, *args):
        done = threading.Event()
        def loop():
            while not done.wait(0.02):
                self.serve()
        server = threading.Thread(target=loop)
        server.start()
        try:
            with contextlib.redirect_stdout(io.StringIO()) as output:
                code = self.client.main(list(args))
        finally:
            done.set()
            server.join()
        return code, output.getvalue()

    def test_runs_the_visible_tests_and_leaves_the_project_alone(self):
        before = sorted(p.relative_to(self.root) for p in (self.root / "project").rglob("*"))
        code, output = self.ask("-q")
        self.assertEqual(code, 0, output)
        self.assertRegex(output, r"5 passed in ")
        self.assertEqual(before, sorted(p.relative_to(self.root) for p in (self.root / "project").rglob("*")))

    def test_reports_failures(self):
        (self.root / "project/tests/test_new.py").write_text("def test_no():\n    assert 1 == 2\n")
        code, output = self.ask("tests/test_new.py", "-q")
        self.assertEqual(code, 1)
        self.assertIn("1 failed", output)

    def test_only_harmless_arguments(self):
        for args in ([], ["-q"], ["tests"], ["tests/test_split.py::test_even_split"], ["-k", "even"], ["--tb=short", "-x"]):
            self.assertEqual(self.daemon.allowed(args), args)
        for args in (["-p", "x"], ["--rootdir=/"], ["../x"], ["tests/../../x"], ["/etc"], ["-c", "x"], ["-k"], ["-k", "a b"],
                     ["-o", "x=y"], ["--basetemp=/x"], ["@file"], [1], "-q", None, ["-q"] * 21, ["-q\n"], ["--junitxml=x"]):
            self.assertIsNone(self.daemon.allowed(args), args)

    def test_refuses_links_pipes_and_broken_requests(self):
        box, secret = self.root / "testbox", self.root / "secret"
        secret.write_text('["PRIVATE"]')
        os.symlink(secret, box / ("a" * 32 + ".req"))
        os.mkfifo(box / ("b" * 32 + ".req"))
        (box / ("c" * 32 + ".req")).write_text("{")
        (box / ("d" * 32 + ".req")).write_text(json.dumps(["-q" + " " * 5000]))
        (box / "e.req").write_text("[]")
        self.serve()
        answers = [json.loads(p.read_text()) for p in (self.root / "testout").glob("*.json")]
        self.assertEqual([a["exit"] for a in answers], [4] * 4)
        self.assertNotIn("PRIVATE", json.dumps(answers))
        self.assertEqual([p.name for p in box.iterdir()], ["e.req"])
        self.assertTrue(secret.exists())

    def test_a_failed_copy_is_not_tested(self):
        bad = self.root / "project/locked"
        bad.write_text("x")
        real = self.daemon.subprocess.Popen
        def popen(command, **options):
            return real(["sh", "-c", "printf partial; exit 2"] if command[0] == "tar" else command, **options)
        with patch.object(self.daemon.subprocess, "Popen", popen):
            code, output = self.ask("-q")
        self.assertEqual((code, output), (4, "The test request could not be read.\n"))

    def test_a_removed_or_replaced_request_does_not_stop_the_runner(self):
        folder = os.open(self.root / "testbox", os.O_RDONLY)
        self.addCleanup(os.close, folder)
        for number, make in enumerate((lambda path: None, pathlib.Path.mkdir)):
            name = f"{number:032x}"
            make(self.root / "testbox" / f"{name}.req")
            self.daemon.answer(folder, f"{name}.req", name)
            self.assertEqual(json.loads((self.root / "testout" / f"{name}.json").read_text())["exit"], 4)

    def test_a_link_in_the_project_is_copied_as_a_link(self):
        os.symlink("/etc/td/claude.env", self.root / "project/tests/leak.txt")
        with subprocess.Popen(["tar", "-tvf", "-"], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as tar:
            listing = tar.communicate(self.daemon.copy_project())[0].decode()
        self.assertIn("leak.txt -> /etc/td/claude.env", listing)

    def test_output_is_cut_but_the_run_finishes(self):
        (self.root / "project/tests/test_loud.py").write_text("def test_loud():\n    print('x' * 500_000)\n    assert 0\n")
        code, output = self.ask("tests/test_loud.py", "-q")
        self.assertEqual((code, len(output)), (1, self.daemon.MAX_OUTPUT))

    def test_sandbox_has_every_restriction(self):
        box = " ".join(self.real_box)
        for part in ("--uid=tester", "PrivateNetwork=yes", "NoNewPrivileges=yes", "ProtectSystem=strict", "MemoryMax=1G",
                     "TasksMax=64", "RuntimeMaxSec=60", "ProtectProc=invisible"):
            self.assertIn(part, box)
        hidden = next(p for p in self.real_box if p.startswith("InaccessiblePaths="))
        for path in ("/.sprite", "/home", "/etc/td", "/srv/td/fight", "/root"):
            self.assertIn(path, hidden)
        self.assertEqual(load("td-testd").AS_FIGHTER, {"user": "fighter", "group": "fighter", "extra_groups": []})


class Guard(unittest.TestCase):
    def ask(self, text):
        return subprocess.run([sys.executable, "-I", HERE / "setup/td-bash-guard"], input=text, text=True,
                              capture_output=True).returncode

    def test_allows_only_plain_pytest(self):
        for command in ("pytest", "pytest -q", "pytest tests/test_split.py::test_even_split -q", "pytest --tb=short"):
            self.assertEqual(self.ask(json.dumps({"tool_input": {"command": command}})), 0, command)
        for command in ("ls", "cat /etc/td/claude.env", "env", "pytest; ls", "pytest && ls", "pytest | cat", "pytest > x",
                        "pytest $(id)", "pytest `id`", "pytest\nls", "pytest\n", " pytest", "pytest  -q", "X=1 pytest",
                        "/opt/td/shims/pytest", "python -m pytest", "pytest $HOME", "pytest ~", "pytest 'a'", "bash", ""):
            self.assertEqual(self.ask(json.dumps({"tool_input": {"command": command}})), 2, command)

    def test_every_surprise_blocks(self):
        for text in ("", "{", "[]", "{}", '{"tool_input": null}', '{"tool_input": {"command": 5}}',
                     '{"tool_input": {"command": "pytest", "run_in_background": true}}'):
            self.assertEqual(self.ask(text), 2, text)

    def test_settings_run_the_guard_before_bash(self):
        hook = json.loads((HERE / "setup/claude-managed-settings.json").read_text())["hooks"]["PreToolUse"]
        self.assertEqual([(h["matcher"], h["hooks"][0]["command"]) for h in hook], [("Bash", "/opt/td/bin/td-bash-guard")])


class Commands(unittest.TestCase):
    def test_both_tools_get_the_same_runner(self):
        script = (HERE / "run-fight.sh").read_text()
        self.assertEqual(len(re.findall(r'start_tests "\$1" &&', script)), 2)
        self.assertIn('writable_roots=["/srv/td/testbox"]', script)
        self.assertIn("PATH=/opt/td/shims:", (HERE / "setup/td-fight").read_text())


if __name__ == "__main__":
    unittest.main()
