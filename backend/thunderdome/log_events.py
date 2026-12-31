import json
import re
from collections import deque
from datetime import UTC, datetime, timedelta

from .commands import BLOCKED_HOSTS, runs_pytest, unwrap
from .publication import PROJECT

SUMMARY = re.compile(
    r"((?:\d+ (?:passed|failed|errors?|skipped|xfailed|xpassed|deselected|warnings?)(?:, )?)+) in \d+(?:\.\d+)?s"
    r"(?: \(\d+:\d\d:\d\d\))?"
)
FETCH_FAILED = re.compile(r"could not resolve|couldn't resolve|unable to (?:access|resolve)|failed to connect|"
                          r"connection (?:refused|timed out|reset)|network is unreachable|name resolution", re.I)
EXIT_CODE = re.compile(r"(?:Error: )?Exit code (\d{1,3})\b")
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def step(kind, data, corner, t_ms=None, **private):
    """One private step of a fighter, with its raw data. storage.event() makes the public form of it."""
    return {"type": kind, "data": data, "corner": corner, "t_ms": t_ms, **private}


def integer(value):
    return value if type(value) is int and -(2**63) <= value < 2**63 else None


def json_lines(text):
    for line in text.splitlines():
        if item := json_object(line):
            yield item


def json_object(line):
    try:
        return object_value(json.loads(line))
    except (ValueError, RecursionError):
        return {}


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


def shows_attempt(output):
    """Whether the command's own output says that it could not reach a blocked address."""
    return isinstance(output, str) and any(
        len(line) <= 2000 and FETCH_FAILED.search(line) and any(host in line for host in BLOCKED_HOSTS)
        for line in output.splitlines())


def command_events(command, exit_code, output, completed, cwd, corner, time=None, ran=None):
    original = unwrap(command)
    # "ran" is for the foul check only: True, False, or None when nothing says.
    if exit_code is not None or shows_attempt(output):
        ran = True
    yield step("command", {"command": original, "exit_code": exit_code}, corner, time,
               ran=ran, attempt_shown=shows_attempt(output))
    if completed and runs_pytest(original) and isinstance(output, str):
        # Line by line, so odd output cannot make this slow.
        summary = next((match for line in output.splitlines()
                        if len(line) <= 400 and (match := SUMMARY.fullmatch(line.strip(" \t=")))), None)
        if summary:
            counts = {label: int(count) for count, label in re.findall(r"(\d+) (\w+)", summary[1])
                      if len(count) <= 9}
            passed, failed = counts.get("passed", 0), counts.get("failed", 0)
            if "passed" in counts or "failed" in counts:
                yield step("test_run", {"passed": passed, "failed": failed}, corner, time)


def relative_time(timestamp, opening, start, duration):
    """Time since the opening bell, or None if it falls outside the corner's own run."""
    if not isinstance(timestamp, str) or opening is None or start is None or duration is None:
        return None
    if re.search(r"[.,]\d{7}", timestamp):
        return None  # Python would silently drop digits past microseconds.
    try:
        parsed = datetime.fromisoformat(timestamp)
        if parsed.tzinfo is None:
            return None
        delta = parsed - EPOCH
        if timedelta(milliseconds=start) <= delta <= timedelta(milliseconds=start + duration):
            return delta // timedelta(milliseconds=1) - opening
    except (ValueError, OverflowError):
        pass
    return None


def codex_step(raw, corner, cwd):
    item = object_value(raw.get("item"))
    kind, command = item.get("type"), item.get("command")
    completed = raw.get("type") == "item.completed"
    if kind == "agent_message" and completed and isinstance(item.get("text"), str):
        yield step("message", {"message": item["text"]}, corner)
    elif kind == "file_change" and completed:
        paths = [path for change in objects(item.get("changes"))
                 if (path := path_value(change.get("path"), cwd)) is not None]
        yield step("file_edit", {"paths": paths}, corner)
    elif kind == "command_execution" and isinstance(command, str):
        declined = item.get("status") == "declined"
        yield from command_events(command, integer(item.get("exit_code")) if completed and not declined else None,
                                  item.get("aggregated_output"), completed, cwd, corner,
                                  ran=False if declined else None)


def claude_step(block, result, corner, cwd, time):
    if block.get("type") == "text" and isinstance(block.get("text"), str):
        yield step("message", {"message": block["text"]}, corner)
    if block.get("type") != "tool_use":
        return
    tool, args = block.get("name"), object_value(block.get("input"))
    if tool in ("Read", "Grep", "Glob"):
        action = "read" if tool == "Read" else "search"
        path = path_value(args.get("file_path") if tool == "Read" else args.get("path"), cwd)
        yield step("file_read", {"action": action, "path": path}, corner, time)
    elif tool in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        # Newer versions of the tool call the edited file "path".
        path = path_value(args.get("file_path") or args.get("notebook_path") or args.get("path"), cwd)
        yield step("file_edit", {"paths": [path] if path else []}, corner, time)
    elif tool == "Bash" and isinstance(args.get("command"), str):
        _, output, details = result or (None, {}, {})
        contents = output.get("content")
        if isinstance(contents, list):
            contents = "\n".join(part["text"] for part in objects(contents)
                                 if part.get("type") == "text" and isinstance(part.get("text"), str))
        code = integer(details.get("exitCode", details.get("exit_code")))
        failed = EXIT_CODE.match(contents) if isinstance(contents, str) and output.get("is_error") else None
        if code is None and failed:
            code = int(failed[1])
        # A command that Claude Code refused comes back as an error without an exit code.
        ran = None if result is None else code is not None or "stdout" in details
        yield from command_events(
            args["command"], code, contents, result is not None, cwd, corner, time, ran=ran,
        )


class ToolLog:
    def __init__(self, corner, cwd=None):
        self.corner = corner
        self.cwd = cwd
        self.pending = deque()
        self.results = {}
        self.completed = set()
        self.tool_uses = set()
        self.previous_time = 0

    def push(self, raw):
        kind = raw.get("type")
        if self.corner == "a":
            if kind == "system" and raw.get("subtype") == "init" and isinstance(raw.get("cwd"), str):
                if self.cwd is None:
                    self.cwd = raw["cwd"].rstrip("/")
            if kind == "assistant" and not raw.get("error"):
                for block in objects(object_value(raw.get("message")).get("content")):
                    if block.get("type") == "tool_use":
                        key = block.get("id")
                        if isinstance(key, str):
                            if key in self.tool_uses:
                                continue
                            self.tool_uses.add(key)
                    self.pending.append(block)
            if kind == "user":
                for block in objects(object_value(raw.get("message")).get("content")):
                    key = block.get("tool_use_id")
                    if block.get("type") == "tool_result" and isinstance(key, str):
                        self.results.setdefault(
                            key, (raw.get("timestamp"), block, object_value(raw.get("tool_use_result", raw.get("toolUseResult")))),
                        )
            return

        item = object_value(raw.get("item"))
        item_id = item.get("id")
        if kind == "item.completed":
            if isinstance(item_id, str):
                if item_id in self.completed:
                    return
                self.completed.add(item_id)
            self.pending.append(raw)
        elif (kind == "item.started" and isinstance(item_id, str)
              and item.get("type") == "command_execution"):
            self.pending.append(raw)

    def drain(self, *, opening=None, start=None, duration=None, final=False, budget=None):
        cwd = self.cwd or PROJECT
        while self.pending and (budget is None or budget > 0):
            raw = self.pending[0]
            if self.corner == "a":
                key = raw.get("id")
                tool_use = raw.get("type") == "tool_use"
                result = self.results.get(key) if tool_use and isinstance(key, str) else None
                if tool_use and not final and (
                    result is None or (isinstance(result[0], str) and (duration is None or start is None))
                ):
                    break
                time = relative_time(result[0], opening, start, duration) if result else None
                if time is not None:
                    if time < self.previous_time:
                        time = None
                    else:
                        self.previous_time = time
                items = claude_step(raw, result, self.corner, cwd, time)
            else:
                started = raw.get("type") == "item.started"
                completed = started and raw["item"]["id"] in self.completed
                if started and not completed and not final:
                    break
                items = () if completed else codex_step(raw, self.corner, cwd)
            self.pending.popleft()
            if budget is not None:
                budget -= 1
            yield from items


def codex_events(log, corner, cwd):
    parser = ToolLog(corner, cwd)
    for raw in log:
        parser.push(raw)
    yield from parser.drain(final=True)


def claude_events(log, corner, cwd, opening, start, duration):
    parser = ToolLog(corner, cwd)
    for raw in log:
        parser.push(raw)
    yield from parser.drain(opening=opening, start=start, duration=duration, final=True)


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
