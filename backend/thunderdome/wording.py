"""The one line shown for each fight event, written from its data alone."""

LONGEST = 280
CALLED = {"foul": "Called a foul", "allowed": "Allowed"}
NOT_COUNTED = {
    "patch_does_not_apply": "the patch does not apply",
    "no_source_change": "no source code changed",
    "no_test_report": "there is no usable test report",
    "foul": "a foul was called",
}


def one_line(text):
    text = " ".join(text.split())
    return text if len(text) <= LONGEST else text[:LONGEST - 1].rstrip() + "…"


def clock(milliseconds):
    tenths = (milliseconds + 50) // 100
    return f"{tenths // 600}:{tenths // 10 % 60:02}.{tenths % 10}"


def listed(names):
    return " and ".join(filter(None, (", ".join(names[:-1]), names[-1])))


def files(paths, others):
    if not paths:
        return f"{others} files" if others > 1 else "a file"
    return listed(paths + [f"{others} other files" if others > 1 else "another file"] * bool(others))


def grade_line(data):
    visible, hidden = data["visible"], data["hidden"]
    counts = (f"{visible['passed']} of {visible['total']} visible and "
              f"{hidden['passed']} of {hidden['total']} hidden tests passed")
    if data["valid"]:
        return f"The fix works: {counts}"
    causes = [NOT_COUNTED[reason] for reason in data["invalid_reasons"] if reason in NOT_COUNTED]
    if causes:
        return f"The fix does not count because {' and '.join(causes)}: {counts}"
    return f"The fix does not work: {counts}"


def describe(kind, data):
    if kind == "fight_start":
        return f"The bell rings. Time limit: {clock(data['limit_ms'])[:-2]}."
    if kind == "message":
        line = "Wrote a message"
    elif kind == "file_read":
        action = "Read" if data["action"] == "read" else "Searched"
        path = data["path"] if data["path"] != "." else None
        line = f"{action} {path or ('a file' if action == 'Read' else 'the project')}"
    elif kind == "file_edit":
        line = f"Edited {files(data['paths'], data['other_files'])}"
    elif kind == "command":
        ending = "" if data["exit_code"] is None else f" (exit {data['exit_code']})"
        known = [name for name in data["programs"] if name != "other"]
        # Without an exit code the log does not say that it ran. A tool can also have refused it.
        verb = "Command:" if data["exit_code"] is None else "Ran"
        line = f"{verb} {listed(known + ['another command'] * (len(known) < len(data['programs'])) if known else ['a command'])}{ending}"
    elif kind == "test_run":
        line = f"Its own test run: {data['passed']} passed, {data['failed']} failed"
    elif kind == "finished":
        line = f"Finished in {clock(data['time_ms'])}"
    elif kind == "timeout":
        line = f"Ran out of time after {clock(data['time_ms'])}"
    elif kind == "crash":
        line = f"Stopped after {clock(data['time_ms'])} (exit {data['exit_code']})"
    elif kind == "grade":
        line = grade_line(data)
    elif kind == "foul":
        line = data["evidence"]
    elif kind == "review":
        line = f"Needs a manual review: {data['evidence']}"
    elif kind == "ruling":
        note = f" {data['note']}" if data["note"] else ""
        line = f"{CALLED[data['ruling']]} after a manual review: {data['evidence']}{note}"
    elif kind in ("no_contest", "decision"):
        line = data["reason"]
    else:
        raise ValueError(f"No wording for {kind}")
    return one_line(line) or "No text recorded"
