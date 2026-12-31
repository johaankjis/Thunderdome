"""Decide whether a run counts, using only events the coding tool itself wrote.

read_result.py RUN_DIR writes RUN_DIR/result.json. Exits 0 to grade the run, 3 for a no contest.
Text written by a model or printed by a command never counts, so a fighter cannot talk its way out of a loss.
"""
import json
import pathlib
import re
import sys

from watch_cli import claude_restricted, usage_allowed

CLAUDE = {"authentication_failed": "login", "oauth_org_not_allowed": "login", "billing_error": "usage limit", "rate_limit": "usage limit"}
CLAUDE_STATUS = {401: "login", 429: "usage limit"}
CODEX = [("login", r"\b401 Unauthorized|access token could not be refreshed|session could not be refreshed|log out and sign in again"),
         ("usage limit", r"hit your usage limit|usage limit has been reached|\b429 Too Many Requests|Quota exceeded|out of credits")]
CHANGED_MODEL = "a different model answered"
MODEL = re.compile(r"[\w.:/\[\]-]{1,80}")


def events(text):
    for line in text.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            yield event


def read_claude(text, paid=False):
    problem, selected, used = None, None, set()
    for e in events(text):
        kind, message = e.get("type"), e.get("message")
        if kind == "system" and e.get("subtype") == "init":
            selected = e.get("model")
        elif kind == "system" and e.get("subtype") == "api_retry":
            problem = CLAUDE.get(e.get("error")) or CLAUDE_STATUS.get(e.get("error_status"), problem)
        elif kind == "rate_limit_event" and not usage_allowed(e.get("rate_limit_info"), paid):
            problem = "usage limit"
        elif kind == "assistant" and isinstance(message, dict):
            if e.get("error"):
                problem = CLAUDE.get(e["error"])
            else:  # A real answer means any earlier problem was temporary.
                problem = None
                used.add(message.get("model"))
        elif kind == "result":
            problem = CLAUDE_STATUS.get(e.get("api_error_status"), problem) if e.get("is_error") else None
    return problem, selected, used - {"<synthetic>", None}


def read_codex(text):
    problem, answered = None, False
    for e in events(text):
        kind, item = e.get("type"), e.get("item")
        if kind in ("error", "turn.failed"):
            message = str(e.get("message") or (e.get("error") or {}).get("message"))
            problem = next((name for name, pattern in CODEX if re.search(pattern, message)), None)
        elif kind == "turn.completed" or (kind == "item.completed" and (item or {}).get("type") != "error"):
            problem, answered = None, True
    return problem, answered


def check_claude(run):
    text = (run / "events-a.jsonl").read_text(errors="replace")
    timing = json.loads((run / "time-a.json").read_text())
    problem, selected, used = read_claude(text)
    stream = list(events(text))
    inits = [e for e in stream if e.get("type") == "system" and e.get("subtype") == "init"]
    reply_ok = any(e.get("type") == "result" and e.get("is_error") is False
                   and e.get("result", "").strip() == "OK" for e in stream)
    passed = (timing["exit"] == 0 and timing["leftover_processes"] == 0 and not problem and used and reply_ok
              and len(inits) == 1 and claude_restricted(inits[0]))
    result = {"official": False, "outcome": "verified" if passed else "no contest",
              "a": {"model_selected": model_name(selected),
                    "models_used": sorted(filter(None, map(model_name, used))),
                    "tools": sorted(inits[0]["tools"]) if passed else [],
                    "problem": problem, **timing}}
    (run / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    return 0 if passed else 3


def model_name(name):
    return name if isinstance(name, str) and MODEL.fullmatch(name) else None


def saved_models(path):
    """The names that codex_models.py found. A list that did not arrive whole counts as empty."""
    try:
        names = json.loads(path.read_text(errors="replace"))
    except ValueError:
        return []
    return [name for name in names if isinstance(name, str)] if isinstance(names, list) else []


def same_model(names):
    """Ignore a context size such as [1m] and a release date. Those still name the same model."""
    return len({re.sub(r"\[.*?\]|-\d{8}(?=\[|$)", "", name) for name in names if name}) <= 1


def no_contest(run, reason):
    path = run / "result.json"
    result = json.loads(path.read_text()) if path.exists() else {"official": False}
    result["outcome"] = "no contest"
    result.setdefault("no_contest_reasons", []).append(reason)
    path.write_text(json.dumps(result, indent=2) + "\n")
    print("no contest:", reason)
    return 3


def main(run):
    meta = json.loads((run / "meta.json").read_text())
    real, paid = meta["mode"] == "real", meta.get("claude_paid_usage") is True
    result = {"official": False, "outcome": "graded", "no_contest_reasons": []}
    for corner, tool in (("a", "claude"), ("b", "codex")):
        text = (run / f"events-{corner}.jsonl").read_text(errors="replace")
        if tool == "claude":
            problem, selected, used = read_claude(text, paid)
            inits = [e for e in events(text) if e.get("type") == "system" and e.get("subtype") == "init"]
            if real and inits and not all(map(claude_restricted, inits)):
                problem = "unexpected Claude tools or connectors"
            responded = bool(used)
            models = {selected, *used}
        else:
            # Codex does not name its model in its events. Its session file does.
            saved = saved_models(run / "models-b.json")
            problem, responded = read_codex(text)
            selected = saved[-1] if saved else None
            used = set()
            models = set(saved)
        time = json.loads((run / f"time-{corner}.json").read_text())
        if real and not problem:
            if time["leftover_processes"] != 0:
                problem = "process cleanup or status check failed"
            elif not responded or not model_name(selected) or time["exit"] == 77:
                # 77 means watch_cli saw the tool report an error. Any other crash after an answer is the tool's own.
                problem = "CLI, transport or provider failure"
        if not problem and not same_model(filter(model_name, models)):
            problem = CHANGED_MODEL
        result[corner] = {"tool": tool, "model_selected": model_name(selected),
                          "models_used": sorted(filter(None, map(model_name, used))),
                          "problem": problem, **time}
        if tool == "codex":
            result[corner]["models_requested"] = sorted(set(filter(None, map(model_name, saved))))
        if problem:
            result["outcome"] = "no contest"
            result["no_contest_reasons"].append(f"{tool}: {problem}")
    (run / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(result["outcome"], *result["no_contest_reasons"])
    return 3 if result["outcome"] == "no contest" else 0


if __name__ == "__main__":
    run = pathlib.Path(sys.argv[1])
    if sys.argv[2:3] == ["--check-claude"]:
        sys.exit(check_claude(run))
    if sys.argv[2:3] == ["--no-contest"]:
        sys.exit(no_contest(run, sys.argv[3]))
    sys.exit(main(run))
