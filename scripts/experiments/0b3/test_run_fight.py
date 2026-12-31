"""Drive run-fight.sh against a fake Fly program in a temporary copy. Never touches a Sprite or an AI tool."""
import json
import os
import pathlib
import shutil
import signal
import subprocess
import tempfile
import time
import unittest

HERE = pathlib.Path(__file__).parent
FAKE = r'''#!/usr/bin/env python3
import hashlib, json, os, pathlib, sys, time
root = pathlib.Path(__file__).parent; args = sys.argv[1:]; line = " ".join(args)
with open(root / "calls", "a") as log: log.write(json.dumps([time.time(), args]) + "\n")
fail = os.environ.get("FAKE_FAIL")
if fail and fail in line: sys.exit(1)
cold = root / ("cold-" + ("a" if "td-fighter-a" in line else "b"))
if os.environ.get("FAKE_COLD") and "restore" in args and not cold.exists():
    cold.touch(); sys.exit(1)
corner = "a" if "td-fighter-a" in line else "b"
if "td-fight 90 pytest" in line: print(os.environ.get("FAKE_VISIBLE", "5") + " passed in 0.01s")
elif "/tmp/td-benchmark" in args and "file" in args:
    tar = pathlib.Path(args[-2]) / "fixture.tar"
    assert {p.name for p in tar.parent.iterdir()} == {"fixture.tar", "BUG.md"}
    (root / ("hash-" + corner)).write_text(hashlib.sha256(tar.read_bytes()).hexdigest())
elif "td-benchmark/fixture.tar" in line or "preflight" in line and (root / ("hash-" + corner)).exists():
    print((root / ("hash-" + corner)).read_text())
elif "--version" in line: print("2.1.286")
elif "preflight" in line: print("0c355dd3a807c210b36ac99ab86753defd7e26ffe8bb7e9f738e6f01d081d5e8")
elif "td-collect" in line: sys.stdout.write(os.environ.get("FAKE_PATCH_" + corner.upper(), ""))
elif "td-grade" in line: print(json.dumps({"grade": "pass", "tests": 10, "not_passed": [], "missing": []}))
elif "pgrep -cu" in line: print(0)
elif "session" in line and "glob" in line: print('["gpt-x"]')
elif "--stdin" in args:
    secret = sys.stdin.readline().strip(); sys.stdin.read(); limit = int(args[args.index("sudo") + 2])
    print(json.dumps({"td_clock": secret, "event": "start"}), flush=True)
    print(json.dumps({"td_clock": "forged", "event": "end", "ms": 1, "exit": 0, "timed_out": False}), flush=True)
    if corner == "a":
        print(json.dumps({"type": "system", "subtype": "init", "model": "m", "claude_code_version": "2.1.286", "plugins": [],
                          "tools": ["Read", "Edit", "Write", "Glob", "Grep", "Bash"], "mcp_servers": []}), flush=True)
        print(json.dumps({"type": "assistant", "message": {"model": "m", "content": []}}), flush=True)
    else: print(json.dumps({"type": "turn.completed"}), flush=True)
    if os.environ.get("FAKE_LEAK") == corner: sys.stderr.write(json.dumps({"n": json.dumps({"refresh_" + "token": "made-up"})}))
    time.sleep(float(os.environ.get("FAKE_SECONDS", "0.3")))
    if os.environ.get("FAKE_DROP") == corner: sys.exit(255)
    code = int(os.environ.get("FAKE_EXIT", "0"))
    print("\n" + json.dumps({"td_clock": secret, "event": "end", "ms": 4321, "exit": code, "timed_out": False}), flush=True)
    sys.exit(code)
'''


class RunFight(unittest.TestCase):
    def setUp(self):
        self.root = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.folder = self.root / "scripts/experiments/0b3"
        package = "backend/thunderdome"
        shutil.copytree(HERE.parents[2] / package, self.root / package, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(HERE, self.folder, ignore=shutil.ignore_patterns("__pycache__", "tdfly"))
        (self.folder / "tdfly").write_text(FAKE)
        (self.folder / "tdfly").chmod(0o755)

    def start(self, *args, run_id="run1", **env):
        clean = {"PATH": os.environ["PATH"], "HOME": str(self.root), "TD_RUN_ID": run_id, **env}
        return subprocess.Popen([self.folder / "run-fight.sh", *(args or ["--approved-by-johaan"])], env=clean,
                                start_new_session=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    def run_folder(self, runs="runs", run_id="run1"):
        return self.root / ".tools/experiment-0b3" / runs / run_id

    def calls(self):
        return [json.loads(line) for line in (self.folder / "calls").read_text().splitlines()]

    def assert_clean(self):
        for corner in "ab":
            last = [" ".join(args) for _, args in self.calls() if f"td-fighter-{corner}" in " ".join(args)][-3:]
            self.assertIn("deny-all.json", last[0])
            self.assertIn("restore", last[1])
            self.assertIn("grade-m11", last[1])
            self.assertIn("stop", last[2])

    def wait_for(self, check):
        deadline = time.monotonic() + 15
        while not check():
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.02)

    def test_a_full_fight_follows_the_server_protocol(self):
        fight = self.start()
        output = fight.communicate(timeout=30)[0]
        self.assertEqual(fight.returncode, 0, output)
        run = self.run_folder()
        self.assertEqual((run / "stage").read_text(), "grading\n")
        self.assertEqual(json.loads((run / "result.json").read_text())["outcome"], "graded")
        for corner in "ab":
            self.assertEqual(json.loads((run / f"start-{corner}.json").read_text())["start_ms"],
                             json.loads((run / f"time-{corner}.json").read_text())["start_ms"])
            # The Sprite's clock counts, not the controller's, and a fighter cannot print its own time.
            self.assertEqual(json.loads((run / f"time-{corner}.json").read_text())["ms"], 4321)
            self.assertNotIn("4321", (run / f"events-{corner}.jsonl").read_text())
            self.assertIn("forged", (run / f"events-{corner}.jsonl").read_text())
        self.assert_clean()
        self.assertTrue((run / "cleaned").exists())
        restored = [args[-1] for _, args in self.calls() if "restore" in args]
        self.assertEqual((restored.count("fight-m11"), restored.count("grade-m11")), (2, 4))
        tools = {("claude" if "claude" in args else "codex"): args for _, args in self.calls() if "--stdin" in args}
        self.assertIn("Read,Edit,Write,Glob,Grep,Bash", tools["claude"])
        self.assertIn("Bash(pytest *)", tools["claude"])
        self.assertIn('sandbox_workspace_write.writable_roots=["/srv/td/testbox"]', tools["codex"])
        self.assertIn("sandbox_workspace_write.network_access=false", tools["codex"])

    def test_paid_claude_usage_is_approved_for_one_fight_only(self):
        store = self.root / ".tools/experiment-0b3"
        store.mkdir(parents=True)
        (store / "claude-paid-usage").write_text("run1\n")
        for run_id, paid in (("run1", True), ("run2", False)):
            fight = self.start(run_id=run_id)
            output = fight.communicate(timeout=30)[0]
            self.assertEqual(fight.returncode, 0, output)
            self.assertIs(json.loads((self.run_folder(run_id=run_id) / "meta.json").read_text())["claude_paid_usage"], paid)
        watched = [args[args.index("env") - 1] for _, args in self.calls() if "--stdin" in args]
        self.assertEqual(sorted(watched), ["claude", "claude-paid", "codex", "codex"])

    def test_a_sprite_that_is_still_waking_up_is_restored_again(self):
        fight = self.start(FAKE_COLD="1")
        output = fight.communicate(timeout=30)[0]
        self.assertEqual(fight.returncode, 0, output)
        self.assertEqual(json.loads((self.run_folder() / "result.json").read_text())["outcome"], "graded")
        restored = [args[-1] for _, args in self.calls() if "restore" in args]
        self.assertEqual((restored.count("fight-m11"), restored.count("grade-m11")), (4, 4))
        self.assert_clean()

    def benchmark(self):
        bug = self.root / ".tools/benchmarks/b_second"
        (bug / "fixture/tests").mkdir(parents=True)
        (bug / "hidden").mkdir()
        (bug / "bug.json").write_text(json.dumps({"id": bug.name, "title": "A counting bug", "type": "python",
                                                  "publish_code": False}))
        (bug / "BUG.md").write_text("The count is too small.\n")
        (bug / "source.json").write_text("{}")
        (bug / "reference.patch").write_text("A test double for the reference patch.\n")
        (bug / "fixture/pyproject.toml").write_text("")
        (bug / "fixture/count.py").write_text("def count(): return 0\n")
        (bug / "fixture/tests/test_easy.py").write_text("def test_easy_count(): pass\n")
        (bug / "hidden/test_extra.py").write_text("def test_extra_count(): pass\n")
        return bug.name

    def test_benchmark_is_installed_after_each_restore_before_fight_and_grade(self):
        bug = self.benchmark()
        for run_id, args, folder in (("real", ["--approved-by-johaan"], "runs"),
                                     ("stand", ["--stand-in", "good", "wrong", "5"], "standin-runs")):
            with self.subTest(run_id):
                (self.folder / "calls").unlink(missing_ok=True)
                fight = self.start(*args, "--bug", bug, run_id=run_id, FAKE_VISIBLE="1")
                output = fight.communicate(timeout=30)[0]
                self.assertEqual(fight.returncode, 0, output)
                run = self.run_folder(folder, run_id)
                meta = json.loads((run / "meta.json").read_text())
                self.assertEqual(meta["bug_id"], bug)
                self.assertRegex(meta["materials_sha256"], r"^[0-9a-f]{64}$")
                for corner in "ab":
                    calls = [args for _, args in self.calls() if f"td-fighter-{corner}" in args]
                    positions = lambda word: [i for i, args in enumerate(calls) if word in args]
                    restored = positions("restore")
                    pushed = positions("/tmp/td-benchmark")
                    self.assertEqual(len(pushed), 2)
                    self.assertLess(restored[0], pushed[0])
                    self.assertLess(pushed[0], positions("/opt/td/bin/td-clock")[0])
                    self.assertLess(restored[1], pushed[1])
                    self.assertLess(pushed[1], positions("/tmp/in")[0])
                    launch = next(args for args in calls if "/opt/td/bin/td-clock" in args)
                    if run_id == "stand":
                        command = " ".join(launch)
                        self.assertIn("git apply ../reference.patch" if corner == "a" else "Stand-in edit", command)
                        self.assertEqual(len(positions("/tmp/td-reference.patch")), int(corner == "a"))
                    else:
                        self.assertEqual(positions("/tmp/td-reference.patch"), [])
                self.assertEqual((run / "fixture-a.sha256").read_text(), (run / "fixture-b.sha256").read_text())
                self.assert_clean()

    def test_an_explicit_tabsplit_calls_the_same_sprite_commands(self):
        calls_by_corner = []
        for bug_args in ([], ["--bug", "b_tabsplit"]):
            (self.folder / "calls").unlink(missing_ok=True)
            fight = self.start("--approved-by-johaan", *bug_args, run_id=f"same-{len(bug_args)}")
            output = fight.communicate(timeout=30)[0]
            self.assertEqual(fight.returncode, 0, output)
            calls_by_corner.append([
                [arg.replace(f"same-{len(bug_args)}", "same") for arg in args]
                for corner in "ab" for _, args in self.calls()
                # The backup timer can enter its existing kill command while it is being cancelled.
                if f"td-fighter-{corner}" in args and "pkill" not in args
            ])
        self.assertEqual(*calls_by_corner)

    def test_refuses_unknown_changed_and_unsupported_benchmarks_before_touching_sprites(self):
        bug = self.benchmark()
        for case, args in (
            ("unknown", ["--approved-by-johaan", "--bug", "b_missing"]),
            ("changed", ["--approved-by-johaan", "--bug", bug]),
            ("unsupported", ["--stand-in", "slow", "good", "--bug", bug]),
        ):
            fight = self.start(*args, run_id=case, TD_MATERIALS_SHA256="0" * 64)
            output = fight.communicate(timeout=30)[0]
            self.assertEqual(fight.returncode, 2, output)
        self.assertFalse((self.folder / "calls").exists())

    def test_cancel_cleans_both_fighters_and_leaves_nothing_running(self):
        for stage in ("preparing", "fighting"):
            with self.subTest(stage):
                run_id = f"cancel-{stage}"
                fight = self.start(run_id=run_id, FAKE_SECONDS="60")
                run = self.run_folder(run_id=run_id)
                self.wait_for(lambda: (run / "stage").exists() and (run / "stage").read_text().strip() == stage)
                if stage == "fighting":
                    self.wait_for(lambda: (run / "events-b.jsonl").exists() and (run / "events-b.jsonl").stat().st_size)
                fight.send_signal(signal.SIGTERM)
                output = fight.communicate(timeout=20)[0]
                self.assertEqual(fight.returncode, 3, output)
                self.assertIn("controller interrupted", json.loads((run / "result.json").read_text())["no_contest_reasons"])
                self.assert_clean()
                self.assertTrue((run / "cleaned").exists())
                self.assertEqual(subprocess.run(["pgrep", "-g", str(fight.pid)], capture_output=True, text=True).stdout, "")

    def test_only_one_controller_runs(self):
        first = self.start(FAKE_SECONDS="60")
        self.wait_for(lambda: (self.run_folder() / "stage").exists())
        second = self.start(run_id="run2")
        second.communicate(timeout=10)
        self.assertEqual(second.returncode, 4)
        self.assertFalse(self.run_folder(run_id="run2").exists())
        first.send_signal(signal.SIGTERM)
        first.communicate(timeout=20)

    def test_failures_are_no_contests(self):
        for run_id, fail, reason in (("r1", "td-testd", "setup failed"), ("r2", "td-grade", "grading did not finish cleanly"),
                                     ("r3", "--cold", "cleanup failed")):
            with self.subTest(reason):
                fight = self.start(run_id=run_id, FAKE_FAIL=fail)
                output = fight.communicate(timeout=30)[0]
                self.assertEqual(fight.returncode, 3, output)
                run = self.run_folder(run_id=run_id)
                self.assertIn(reason, json.loads((run / "result.json").read_text())["no_contest_reasons"])
                self.assertEqual((run / "cleaned").exists(), reason != "cleanup failed")

    def test_a_nested_login_stops_the_fight_and_still_cleans_up(self):
        fight = self.start(FAKE_LEAK="b")
        output = fight.communicate(timeout=30)[0]
        self.assertEqual(fight.returncode, 3, output)
        result = json.loads((self.run_folder() / "result.json").read_text())
        self.assertEqual(result["no_contest_reasons"], ["token-like text in restricted run artifacts"])
        self.assertFalse((self.run_folder() / "patch-b.diff").exists())
        self.assert_clean()

    def test_an_odd_patch_never_cancels_the_fight(self):
        spaces = "diff --git b/my notes.txt b/my notes.txt\nnew file mode 100644\n--- /dev/null\n+++ b/my notes.txt\t\n@@ -0,0 +1 @@\n+x\n"
        fight = self.start(FAKE_PATCH_A=spaces, FAKE_PATCH_B="The project cannot be collected.\n")
        output = fight.communicate(timeout=30)[0]
        self.assertEqual(fight.returncode, 0, output)
        run = self.run_folder()
        self.assertEqual((run / "in-a/fix.patch").read_text(), spaces)
        self.assertEqual((run / "patch-a.diff").read_text(), spaces)
        self.assertEqual(json.loads((run / "grade-a.json").read_text())["grade"], "pass")
        self.assertEqual(json.loads((run / "grade-b.json").read_text()), {"grade": "fail", "reason": "patch does not apply"})
        graded = [args for _, args in self.calls() if any("td-grade" in arg for arg in args)]
        self.assertEqual(len(graded), 1)
        self.assertIn("/tmp/in/own.patch", graded[0])
        self.assert_clean()

    def test_a_lost_connection_is_a_no_contest(self):
        fight = self.start(FAKE_DROP="b")
        output = fight.communicate(timeout=30)[0]
        self.assertEqual(fight.returncode, 3, output)
        result = json.loads((self.run_folder() / "result.json").read_text())
        self.assertEqual(result["no_contest_reasons"], ["lost the connection to a fighter"])
        self.assertFalse((self.run_folder() / "time-b.json").exists())
        self.assert_clean()

    def test_a_crash_after_an_answer_is_graded_and_a_reported_error_is_not(self):
        for code, expected in (("1", 0), ("77", 3)):
            fight = self.start(run_id=f"exit{code}", FAKE_EXIT=code)
            output = fight.communicate(timeout=30)[0]
            self.assertEqual(fight.returncode, expected, output)

    def test_refuses_bad_names_reused_folders_and_missing_approval(self):
        for args, run_id in (([], "../x"), ([], "a b"), (["--real"], "ok")):
            fight = self.start(*args, run_id=run_id)
            fight.communicate(timeout=10)
            self.assertEqual(fight.returncode, 2)
        self.run_folder().mkdir(parents=True)
        fight = self.start()
        fight.communicate(timeout=10)
        self.assertEqual(fight.returncode, 2)
        self.assertFalse((self.folder / "calls").exists())


if __name__ == "__main__":
    unittest.main()
