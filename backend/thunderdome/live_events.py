from itertools import count

from .materials import benchmark
from .live_results import unsafe_reason
from .log_events import ToolLog, json_object, merge_corners, object_value
from .publication import MAX_LOG, OVERLAP, has_credential
from .runners import (
    SCANNED, private_session_ids, public_step, read_json, start_ms,
)

TICK_BYTES = 128 * 1024
TICK_READS = 16  # Read no more than this at once, so that a huge log cannot stop the server.


class LogProblem(Exception):
    def __init__(self, code):
        self.code = code


class Tail:
    def __init__(self, path):
        self.path = path
        self.offset = 0
        self.partial = []  # A line of any length, in pieces.
        self.window = b""

    def read(self, *, final=False):
        """New whole lines. Every new byte is checked, also those of a line that is not finished yet."""
        if self.path.is_symlink():
            raise LogProblem("unsafe_output")
        if not self.path.is_file():
            return False, ()
        if self.path.stat().st_size < self.offset:
            raise LogProblem("other")
        with self.path.open("rb") as source:
            source.seek(self.offset)
            chunk = source.read(TICK_BYTES)
        self.offset += len(chunk)
        if chunk:
            self.window = self.window[-OVERLAP:] + chunk
            if self.offset > MAX_LOG or has_credential(self.window):
                raise LogProblem("unsafe_output")
        more = len(chunk) == TICK_BYTES
        lines = []
        first, *others = chunk.split(b"\n")
        self.partial.append(first)
        for part in others:
            lines.append(b"".join(self.partial))
            self.partial = [part]
        if final and not more:
            lines.append(b"".join(self.partial))
            self.partial = []
        return more, lines


class LiveEvents:
    def __init__(self, directory, mode, limit_ms, bug=None):
        self.directory = directory
        self.mode = mode
        self.limit_ms = limit_ms
        self.tails = {key: Tail(directory / f"events-{key}.jsonl") for key in ("a", "b")}
        self.artifacts = {}
        self.behind = False
        self.parsers = {key: ToolLog(key) for key in self.tails}
        self.steps = {key: [] for key in self.tails}
        self.published = dict.fromkeys(self.tails, 0)
        self.bug = bug if bug is not None else benchmark()
        self.private = set(self.bug.private)
        self.sessions = set()
        self.opening_ms = None
        self.starts = {}

    def refresh(self, *, final=False, complete=False):
        """Read what is new. While it is behind, publish nothing, because a login further on is still unread."""
        for key, tail in self.tails.items():
            for reads in count(1):
                more, lines = tail.read(final=final)
                for line in lines:
                    if item := json_object(line.decode("utf-8", errors="replace")):
                        self.sessions.update(private_session_ids(item))
                        self.private.update(self.sessions)
                        if len(self.sessions) > 64:
                            raise LogProblem("other")
                        self.parsers[key].push(item)
                if not more:
                    break
                if reads >= TICK_READS and not (final or complete):
                    self.behind = True
                    break

    def timings(self, *, final=False):
        result = object_value(read_json(self.directory / "result.json", max_bytes=65536)) if final else {}
        return {key: object_value(result.get(key)) |
                object_value(read_json(self.directory / f"time-{key}.json", max_bytes=16384))
                for key in self.tails}

    def read_starts(self, timings):
        for key in self.tails:
            start = start_ms(object_value(read_json(self.directory / f"start-{key}.json", max_bytes=16384)))
            if start is None:
                start = start_ms(timings[key])
            if start is not None:
                self.starts.setdefault(key, start)
        return self.starts

    def drain(self, timings, *, final=False, complete=False):
        if self.opening_ms is None:
            return []
        streams = []
        for key, parser in self.parsers.items():
            batch = list(parser.drain(
                opening=self.opening_ms, start=self.starts.get(key),
                # The time limit, not the time taken, which is only known at the end. Waiting for it would hold
                # back every step that has a time, and the tool would look idle until it stopped.
                duration=self.limit_ms,
                final=final, budget=None if final or complete else 128,
            ))
            self.steps[key].extend(batch)
            if not final:
                streams.append([public_step(step, self.bug.public_paths) for step in self.steps[key][self.published[key]:]])
                self.published[key] = len(self.steps[key])
        return list(merge_corners(streams))

    def resume(self, stored):
        """Restore the publication cursor for each corner. The saved interleaving can depend on arrival order."""
        for key, steps in self.steps.items():
            previous = [{field: value for field, value in event.items() if field not in ("id", "fight_id")}
                        for event in stored if event["corner"] == key]
            if previous != [public_step(step, self.bug.public_paths) for step in steps[:len(previous)]]:
                return False
            self.published[key] = len(previous)
        return True

    def remainder(self):
        return list(merge_corners(
            (public_step(step, self.bug.public_paths) for step in self.steps[key][self.published[key]:])
            for key in self.steps
        ))

    def check_artifacts(self, *, final=False, logs=False):
        """Raise if anything in the run folder looks like a login. Call it before publishing, every time.

        logs says to check the event logs too, once refresh() no longer reads them.
        """
        self.behind = False
        try:
            result = read_json(self.directory / "result.json", max_bytes=65536)
            if unsafe_reason(result):
                raise LogProblem("unsafe_output")
            for pattern in SCANNED:
                if pattern.startswith("events-") and not logs:
                    continue  # refresh() reads those.
                for path in self.directory.glob(pattern):
                    size = path.lstat().st_size
                    known, tail = self.artifacts.get(path, (None, None))
                    if tail is None or size < known or pattern == "result.json" and size != known:
                        tail = Artifact(path)  # New, or written again from the start.
                    for reads in count(1):
                        if not tail.read():
                            break
                        if reads >= TICK_READS and not final:
                            self.behind = True
                            break
                    self.artifacts[path] = (tail.offset, tail)
        except (OSError, ValueError):
            raise LogProblem("unsafe_output") from None  # What cannot be checked is not safe.


class Artifact:
    """A file that is only checked and never parsed. A binary patch can have lines of any length."""

    def __init__(self, path):
        self.path = path
        self.offset = 0
        self.window = b""

    def read(self):
        if self.path.is_symlink() or not self.path.is_file():
            raise LogProblem("unsafe_output")
        with self.path.open("rb") as source:
            source.seek(self.offset)
            chunk = source.read(TICK_BYTES)
        self.offset += len(chunk)
        self.window = self.window[-OVERLAP:] + chunk
        if chunk and (self.offset > MAX_LOG or has_credential(self.window)):
            raise LogProblem("unsafe_output")
        return len(chunk) == TICK_BYTES
