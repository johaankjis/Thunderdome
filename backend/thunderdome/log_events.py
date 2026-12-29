import json
import re
from collections import deque
from datetime import UTC, datetime

from .commands import runs_pytest, unwrap
from .storage import event

PROJECT = "/srv/td/fight/project"
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def integer(value):
    return value if type(value) is int and -(2**63) <= value < 2**63 else None


def json_lines(text):
    for line in text.splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            yield item


def object_value(value):
    return value if isinstance(value, dict) else {}


def objects(value):
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def project_paths(text, cwd):
    for root in sorted({PROJECT, cwd}, key=len, reverse=True):
        if root.startswith("/") and root != "/":
            text = re.sub(re.escape(root) + r"(/|(?=$|[\s\x22\x27\x60;,)]))",
                          lambda m: "" if m[1] else ".", text)
    return text


def path_value(value, cwd):
    if not isinstance(value, str) or not value:
        return None
    return project_paths(value, cwd) or "."


def command_events(command, exit_code, output, completed, cwd, corner, time=None):
    original = unwrap(command)
    display = project_paths(original, cwd)
    yield event("command", {"command": display, "exit_code": exit_code}, corner, time)
    if completed and runs_pytest(original) and isinstance(output, str):
        summary = re.search(
            r"^\s*=*\s*((?:\d+ (?:passed|failed|errors?|skipped|xfailed|xpassed|deselected)(?:, )?)+)"
            r"\s+in\s+\d+(?:\.\d+)?s(?:\s*=*)?\s*$", output, re.M,
        )
        if summary:
            counts = {label: int(count) for count, label in re.findall(r"(\d+) (\w+)", summary[1])
                      if len(count) <= 9}
            passed, failed = counts.get("passed", 0), counts.get("failed", 0)
            if "passed" in counts or "failed" in counts:
                yield event("test_run", {"passed": passed, "failed": failed}, corner, time)


def codex_events(log, corner, cwd):
    completed = {
        item["id"]
        for raw in log if raw.get("type") == "item.completed"
        and isinstance((item := object_value(raw.get("item"))).get("id"), str)
    }
    for raw in log:
        item = object_value(raw.get("item"))
        item_id, kind, command = item.get("id"), item.get("type"), item.get("command")
        if raw.get("type") == "item.started":
            if (kind == "command_execution" and isinstance(command, str)
                    and isinstance(item_id, str) and item_id not in completed):
                yield from command_events(command, None, None, False, cwd, corner)
            continue
        if raw.get("type") != "item.completed":
            continue
        if kind == "agent_message" and isinstance(item.get("text"), str):
            text = project_paths(item["text"], cwd)
            yield event("message", {"message": text}, corner)
        elif kind == "file_change":
            paths = [path for change in objects(item.get("changes"))
                     if (path := path_value(change.get("path"), cwd)) is not None]
            yield event("file_edit", {"paths": paths}, corner)
        elif kind == "command_execution" and isinstance(command, str):
            yield from command_events(command, integer(item.get("exit_code")),
                                      item.get("aggregated_output"), True, cwd, corner)


def relative_time(timestamp, opening, start, duration):
    """Time since the opening bell, or None if it falls outside the corner's own run."""
    if not isinstance(timestamp, str) or start is None or duration is None:
        return None
    try:
        parsed = datetime.fromisoformat(timestamp)
        if parsed.tzinfo is None:
            return None
        delta = parsed - EPOCH
        milliseconds = delta // (datetime.resolution * 1000)
    except (ValueError, OverflowError):
        return None
    return milliseconds - opening if start <= milliseconds <= start + duration else None


def claude_events(log, corner, cwd, opening, start, duration):
    results = {}
    for raw in log:
        if raw.get("type") != "user":
            continue
        blocks = objects(object_value(raw.get("message")).get("content"))
        for block in blocks:
            key = block.get("tool_use_id")
            if block.get("type") == "tool_result" and isinstance(key, str):
                results[key] = (raw.get("timestamp"), block, object_value(raw.get("toolUseResult")))
    previous_time = 0
    for raw in log:
        if raw.get("type") != "assistant":
            continue
        for block in objects(object_value(raw.get("message")).get("content")):
            if block.get("type") == "text" and isinstance(block.get("text"), str):
                text = project_paths(block["text"], cwd)
                yield event("message", {"message": text}, corner)
            if block.get("type") != "tool_use":
                continue
            key = block.get("id")
            result = results.get(key) if isinstance(key, str) else None
            timestamp, output, details = result or (None, {}, {})
            time = relative_time(timestamp, opening, start, duration)
            if time is not None:
                if time < previous_time:
                    time = None
                else:
                    previous_time = time
            tool, args = block.get("name"), object_value(block.get("input"))
            if tool in ("Read", "Grep", "Glob"):
                action = "read" if tool == "Read" else "search"
                path = path_value(args.get("file_path") if tool == "Read" else args.get("path"), cwd)
                yield event("file_read", {"action": action, "path": path}, corner, time)
            elif tool in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
                path = path_value(args.get("file_path") or args.get("notebook_path"), cwd)
                yield event("file_edit", {"paths": [path] if path else []}, corner, time)
            elif tool == "Bash" and isinstance(args.get("command"), str):
                contents = output.get("content")
                if isinstance(contents, list):
                    contents = "\n".join(part["text"] for part in objects(contents)
                                         if part.get("type") == "text" and isinstance(part.get("text"), str))
                yield from command_events(
                    args["command"], integer(details.get("exitCode", details.get("exit_code"))),
                    contents, result is not None, cwd, corner, time,
                )


def merge_corners(streams):
    """Merge by the next known time, preserving each corner's recorded order."""
    queues = []
    for stream in streams:
        group = []
        groups = deque()
        for item in stream:
            group.append(item)
            if item["t_ms"] is not None:
                groups.append((item["t_ms"], group))
                group = []
        if group:
            groups.append((float("inf"), group))
        queues.append(groups)

    while any(queues):
        queue = min((q for q in queues if q), key=lambda q: q[0][0])
        yield from queue.popleft()[1]
