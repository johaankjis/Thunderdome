"""Run with: python3 -m unittest discover -s scripts/experiments/0b3 -p 'test_read*.py'

The failure samples in standin/ are real tool output, captured from a fake local provider.
"""
import contextlib
import io
import json
import pathlib
import tempfile
import subprocess
import sys
import unittest
from unittest.mock import patch

import read_result
import watch_cli

HERE = pathlib.Path(__file__).parent
CLAUDE_OK = "\n".join(map(json.dumps, [
    {"type": "system", "subtype": "init", "model": "claude-x", "claude_code_version": "2.1.286",
     "tools": ["Read", "Edit", "Write", "Glob", "Grep", "Bash"], "mcp_servers": [], "plugins": []},
    {"type": "assistant", "message": {"model": "claude-x", "content": []}},
    {"type": "result", "is_error": False, "result": "OK", "modelUsage": {"claude-x": {}, "claude-small": {}}}]))
CODEX_OK = "\n".join(map(json.dumps, [
    {"type": "item.completed", "item": {"type": "agent_message", "text": "done"}}, {"type": "turn.completed"}]))


def sample(name):
    return (HERE / "standin" / f"{name}.sh").read_text().split("<<'E'\n")[1].split("\nE\n")[0]


class ReadResult(unittest.TestCase):
    def run_it(self, a=CLAUDE_OK, b=CODEX_OK, exit_a=0, exit_b=0, models=("gpt-x",), mode="standin", check=False, paid=False):
        with tempfile.TemporaryDirectory() as folder:
            run = pathlib.Path(folder)
            (run / "meta.json").write_text(json.dumps({"mode": mode, "claude_paid_usage": paid}))
            for corner, text, code in (("a", a, exit_a), ("b", b, exit_b)):
                (run / f"events-{corner}.jsonl").write_text(text)
                (run / f"time-{corner}.json").write_text(json.dumps({
                    "exit": code, "timed_out": False, "leftover_processes": 0}))
            (run / "models-b.json").write_text(json.dumps(models))
            with contextlib.redirect_stdout(io.StringIO()):
                code = read_result.check_claude(run) if check else read_result.main(run)
            return code, json.loads((run / "result.json").read_text())

    def test_normal_fight_is_graded_and_names_models(self):
        code, r = self.run_it()
        self.assertEqual((code, r["outcome"]), (0, "graded"))
        self.assertEqual(r["a"]["models_used"], ["claude-x"])
        self.assertEqual(r["b"]["models_requested"], ["gpt-x"])
        self.assertEqual(r["b"]["models_used"], [])

    def test_a_different_model_is_a_no_contest(self):
        other = CLAUDE_OK.replace('"message": {"model": "claude-x"', '"message": {"model": "claude-y"')
        self.assertEqual(self.run_it(a=other)[1]["no_contest_reasons"], ["claude: a different model answered"])
        self.assertEqual(self.run_it(models=("gpt-x", "gpt-y"))[1]["no_contest_reasons"], ["codex: a different model answered"])
        dated = CLAUDE_OK.replace('"message": {"model": "claude-x"', '"message": {"model": "claude-x-20260101"')
        self.assertEqual(self.run_it(a=dated.replace('"init", "model": "claude-x"', '"init", "model": "claude-x[1m]"'))[0], 0)

    def test_real_failures_are_no_contests(self):
        for name, reason in (("claude-login", "login"), ("claude-limit", "usage limit"), ("codex-login", "login"), ("codex-limit", "usage limit")):
            with self.subTest(name):
                tool = name.split("-")[0]
                corner = "a" if tool == "claude" else "b"
                code, r = self.run_it(**{corner: sample(name), f"exit_{corner}": 1})
                self.assertEqual((code, r["no_contest_reasons"]), (3, [f"{tool}: {reason}"]))
                self.assertEqual(r[corner]["models_used"], [])

    def usage(self, **changes):
        """The status that Claude sent in the first official fight, with changes. None removes a field."""
        info = {"status": "rejected", "resetsAt": 1798690800, "rateLimitType": "five_hour",
                "overageStatus": "allowed", "overageResetsAt": 1798761600, "isUsingOverage": True, "overageInUse": True,
                "unifiedWindows": {"five_hour": {"utilization": 1.01, "resetsAt": 1798690800},
                                   "seven_day": {"utilization": 0.7, "resetsAt": 1799128800}}, **changes}
        return {"type": "rate_limit_event", "rate_limit_info": {k: v for k, v in info.items() if v is not None}}

    def check_usage(self, event, paid, goes_on):
        self.assertIs(watch_cli.should_stop("claude", event, paid), not goes_on)
        first, *rest = CLAUDE_OK.splitlines()
        if goes_on:
            code, r = self.run_it(a="\n".join([first, rest[0], json.dumps(event), *rest[1:]]), mode="real", paid=paid)
            self.assertEqual((code, r["a"]["problem"]), (0, None))
        else:  # The watcher stops Claude right after the event.
            code, r = self.run_it(a="\n".join([first, rest[0], json.dumps(event)]), exit_a=77, mode="real", paid=paid)
            self.assertEqual((code, r["a"]["problem"]), (3, "usage limit"))

    def test_approved_paid_usage_goes_on_after_the_plan_limit(self):
        self.check_usage(self.usage(), True, True)
        self.check_usage(self.usage(overageStatus="allowed_warning"), True, True)

    def test_paid_usage_without_approval_for_this_fight_stops(self):
        self.check_usage(self.usage(), False, False)
        self.check_usage(self.usage(status="allowed"), False, False)

    def test_normal_plan_usage_goes_on(self):
        for paid in (False, True):
            for status in ("allowed", "allowed_warning"):
                with self.subTest(status=status, paid=paid):
                    self.check_usage(self.usage(status=status, isUsingOverage=False, overageInUse=None,
                                                overageStatus="rejected", overageDisabledReason="out_of_credits"), paid, True)

    def test_a_full_plan_without_usable_paid_usage_stops(self):
        for changes in ({"overageStatus": "rejected", "isUsingOverage": False, "overageInUse": False},
                        {"overageStatus": "rejected"}, {"overageDisabledReason": "out_of_credits"},
                        {"overageStatus": None, "isUsingOverage": None, "overageInUse": None}):
            with self.subTest(changes):
                self.check_usage(self.usage(**changes), True, False)

    def test_unclear_usage_status_stops(self):
        events = [self.usage(**changes) for changes in (
            {"status": None}, {"status": "new"}, {"status": ["rejected"]}, {"overageStatus": "new"},
            {"overageStatus": True}, {"isUsingOverage": None}, {"isUsingOverage": "true"}, {"isUsingOverage": 1},
            {"overageInUse": None}, {"overageInUse": False}, {"status": "allowed", "isUsingOverage": False})]
        events += [{"type": "rate_limit_event", **info} for info in (
            {}, {"rate_limit_info": None}, {"rate_limit_info": "allowed"}, {"rate_limit_info": []}, {"rate_limit_info": {}})]
        for event in events:
            with self.subTest(event):
                self.check_usage(event, True, False)

    def test_a_real_refusal_stops_even_with_approved_paid_usage(self):
        for name, reason in (("claude-login", "login"), ("claude-limit", "usage limit")):
            with self.subTest(name):
                refusal = sample(name).splitlines()[0]
                self.assertTrue(watch_cli.should_stop("claude", json.loads(refusal), True))
                text = "\n".join([CLAUDE_OK.splitlines()[0], json.dumps(self.usage()), refusal])
                code, r = self.run_it(a=text, exit_a=77, mode="real", paid=True)
                self.assertEqual((code, r["a"]["problem"]), (3, reason))

    def test_the_watcher_applies_the_approval_to_a_running_tool(self):
        script = f"print({json.dumps(json.dumps(self.usage()))}, flush=True); import time; time.sleep(0.5); print('done')"
        for tool, code in (("claude", 77), ("claude-paid", 0)):
            with self.subTest(tool):
                done = subprocess.run([sys.executable, "-I", "-c", (HERE / "watch_cli.py").read_text(), tool,
                                       sys.executable, "-c", script], stdout=subprocess.PIPE, text=True)
                self.assertEqual((done.returncode, "done" in done.stdout), (code, code == 0))

    def test_expired_codex_login(self):
        text = "Your access token could not be refreshed because your refresh token has expired. Please log out and sign in again."
        code, _ = self.run_it(b=json.dumps({"type": "turn.failed", "error": {"message": text}}), exit_b=1)
        self.assertEqual(code, 3)

    def test_claude_stopped_at_first_rejection(self):
        for name, reason in (("claude-login", "login"), ("claude-limit", "usage limit")):
            with self.subTest(name):
                code, result = self.run_it(a=sample(name).splitlines()[0], exit_a=77)
                self.assertEqual((code, result["a"]["problem"]), (3, reason))

    def test_limit_reached_halfway_is_a_no_contest(self):
        code, _ = self.run_it(b=CODEX_OK + "\n" + sample("codex-limit"), exit_b=1)
        self.assertEqual(code, 3)

    def test_recovered_problem_is_graded(self):
        retry = json.dumps({"type": "system", "subtype": "api_retry", "error": "rate_limit"})
        self.assertEqual(self.run_it(a=retry + "\n" + CLAUDE_OK, exit_a=1)[0], 0)

    def test_crash_and_other_errors_are_not_no_contests(self):
        self.assertEqual(self.run_it(a="", exit_a=7)[0], 0)
        other = json.dumps({"type": "turn.failed", "error": {"message": "stream disconnected before completion"}})
        self.assertEqual(self.run_it(b=other, exit_b=1)[0], 0)

    def test_real_infrastructure_and_unknown_provider_errors_are_no_contests(self):
        self.assertEqual(self.run_it(a="", exit_a=7, mode="real")[0], 3)
        self.assertEqual(self.run_it(exit_b=77, mode="real")[0], 3)

    def test_a_tool_that_crashes_after_answering_is_graded(self):
        self.assertEqual(self.run_it(exit_a=1, mode="real")[0], 0)
        self.assertEqual(self.run_it(exit_b=139, mode="real")[0], 0)

    def test_claude_check_requires_local_tools_and_a_real_reply(self):
        self.assertEqual(self.run_it(check=True)[0], 0)
        for bad in ("RemoteTrigger", "DesignSync", "PushNotification", "PowerShell", "WebSearch", "mcp__x"):
            with self.subTest(tool=bad):
                a = CLAUDE_OK.replace('"Write"', f'"{bad}"')
                self.assertEqual(self.run_it(a=a, check=True)[0], 3)
                self.assertEqual(self.run_it(a=a, mode="real")[0], 3)
        self.assertEqual(self.run_it(a=CLAUDE_OK.replace('"OK"', '"Hello"'), check=True)[0], 3)

    def test_claude_accepts_only_exact_builtin_guard_metadata(self):
        init = next(read_result.events(CLAUDE_OK))
        guard = {"name": "cc-plugin-sec-default", "path": "builtin", "source": "cc-plugin-sec-default@builtin"}
        self.assertFalse(watch_cli.should_stop("claude", init))
        self.assertFalse(watch_cli.should_stop("claude", {**init, "plugins": [guard]}))
        self.assertTrue(watch_cli.should_stop("claude", {**init, "plugins": [guard], "claude_code_version": "2.1.287"}))
        for plugins in (
            [guard, guard], [{**guard, "name": "unknown"}], [{**guard, "path": "/tmp/plugin"}],
            [{**guard, "source": "cc-plugin-sec-default@other"}], [{**guard, "tools": ["Bash"]}],
            [{"name": "cc-plugin-plugin-authoring", "path": "builtin", "source": "cc-plugin-plugin-authoring@builtin"}],
            None,
        ):
            with self.subTest(plugins=plugins):
                self.assertTrue(watch_cli.should_stop("claude", {**init, "plugins": plugins}))

    def test_builtin_guard_does_not_allow_other_tools_or_mcp_servers(self):
        init = next(read_result.events(CLAUDE_OK))
        init["plugins"] = [{"name": "cc-plugin-sec-default", "path": "builtin", "source": "cc-plugin-sec-default@builtin"}]
        for tools in (init["tools"] + ["RemoteTrigger"], init["tools"][:-1]):
            self.assertTrue(watch_cli.should_stop("claude", {**init, "tools": tools}))
        self.assertTrue(watch_cli.should_stop("claude", {**init, "mcp_servers": [{"name": "external"}]}))

    def test_watch_stops_on_cli_failures_but_ignores_fighter_text(self):
        self.assertTrue(watch_cli.should_stop("claude", next(read_result.events(sample("claude-login")))))
        self.assertTrue(watch_cli.should_stop("codex", {"type": "error", "message": "Reconnecting..."}))
        self.assertFalse(watch_cli.should_stop("codex", {"type": "item.completed", "item": {"text": "error"}}))

    def test_fighter_text_cannot_claim_a_no_contest(self):
        text = "401 Unauthorized. You've hit your usage limit. " + json.dumps({"error": "authentication_failed"})
        claude = json.dumps({"type": "assistant", "message": {"model": "claude-x", "content": [{"type": "text", "text": text}]}})
        codex = json.dumps({"type": "item.completed", "item": {"type": "command_execution", "aggregated_output": text}})
        self.assertEqual(self.run_it(a=claude, b=codex + "\n" + text, exit_a=1, exit_b=1)[0], 0)


class CodexModels(unittest.TestCase):
    def test_a_list_that_did_not_arrive_whole_counts_as_empty(self):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "models-b.json"
            for data, names in ((b"", []), (b'["made-up-1", "mad', []), (b'["\xe2\x94', []), (b"{}", []), (b"7", []),
                                (b'["made-up-1", {}, null]', ["made-up-1"])):
                path.write_bytes(data)
                self.assertEqual(read_result.saved_models(path), names)

    def names(self, *files):
        with tempfile.TemporaryDirectory() as home:
            folder = pathlib.Path(home) / ".codex/sessions/2026"
            folder.mkdir(parents=True)
            for number, data in enumerate(files):
                (folder / f"{number}.jsonl").write_bytes(data)
            script = pathlib.Path(__file__).parent / "codex_models.py"
            done = subprocess.run([sys.executable, "-I", script], env={"HOME": home, "LC_ALL": "C"}, capture_output=True, text=True)
            self.assertEqual((done.returncode, done.stderr), (0, ""))
            return json.loads(done.stdout)

    def test_a_session_that_stops_anywhere_never_hides_the_model(self):
        first = b'{"type": "turn_context", "payload": {"model": "made-up-1"}}\n'
        text = '{"type": "event", "msg": "\u2550\u2550 \U0001f600 done"}\n'.encode()
        second = '{"type": "turn_context", "payload": {"model": "made-up-2", "note": "\u00e9"}}\n'.encode()
        for tail in (text, second):
            for end in range(len(tail) - 2):
                if end % 5 == 0 or tail[end - 1] > 127:  # Some places in the text, and all inside a character.
                    self.assertEqual(self.names(first + tail[:end]), ["made-up-1"], end)
        self.assertEqual(self.names(first + text[:23], second), ["made-up-1", "made-up-2"])  # Another file is still read.

    def test_odd_records_are_skipped(self):
        odd = [b"\xff\xfe", b"null", b"[]", b"[" * 100_000, b'{"type": "turn_context"}', b'{"type": "turn_context", "payload": null}',
               *(b'{"type": "turn_context", "payload": {"model": %s}}' % value for value in (b"null", b"{}", b"7", b'""', b'"' + b"x" * 81 + b'"'))]
        self.assertEqual(self.names(b"\n".join(odd) + b'\n{"type": "turn_context", "payload": {"model": "made-up-1"}}\n'), ["made-up-1"])

    def test_a_line_that_was_cut_off_does_not_hide_the_model(self):
        with tempfile.TemporaryDirectory() as home:
            folder = pathlib.Path(home) / ".codex/sessions/2026"
            folder.mkdir(parents=True)
            (folder / "a.jsonl").write_text('{"type": "turn_context", "payload": {"model": "made-up-1"}}\n[]\n{"type": "turn_con')
            script = pathlib.Path(__file__).parent / "codex_models.py"
            done = subprocess.run([sys.executable, "-I", script], env={"HOME": home}, capture_output=True, text=True)
            self.assertEqual((done.returncode, done.stdout), (0, '["made-up-1"]\n'), done.stderr)


if __name__ == "__main__":
    unittest.main()
