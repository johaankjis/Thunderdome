import re

from .grades import inventory
from .log_events import ToolLog, integer, json_object, merge_corners, object_value
from .runners import (
    EXPERIMENT, clean_step, private_session_ids, private_test_names, read_json, start_ms,
)

TOKEN_LIKE = re.compile(rb'sk-ant-[A-Za-z0-9_-]{15}|eyJ[A-Za-z0-9_-]{30}|"(refresh_token|access_token)"\s*:')
TICK_BYTES = 128 * 1024
LINE_BYTES = 256 * 1024
LOG_BYTES = 8 * 1024 * 1024


class LogProblem(Exception):
    def __init__(self, code):
        self.code = code


class Tail:
    def __init__(self, path):
        self.path = path
        self.offset = 0
        self.partial = b""

    def read(self, *, final=False):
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
        if self.offset > LOG_BYTES:
            raise LogProblem("other")
        *lines, self.partial = (self.partial + chunk).split(b"\n")
        more = len(chunk) == TICK_BYTES
        if final and not more and self.partial:
            lines.append(self.partial)
            self.partial = b""
        if len(self.partial) > LINE_BYTES or any(len(line) > LINE_BYTES for line in lines):
            raise LogProblem("other")
        if any(TOKEN_LIKE.search(line) for line in lines):
            raise LogProblem("unsafe_output")
        return more, lines


class LiveEvents:
    def __init__(self, directory, mode, limit_ms):
        self.directory = directory
        self.mode = mode
        self.limit_ms = limit_ms
        self.tails = {key: Tail(directory / f"events-{key}.jsonl") for key in ("a", "b")}
        self.parsers = {key: ToolLog(key) for key in self.tails}
        self.steps = {key: [] for key in self.tails}
        self.published = dict.fromkeys(self.tails, 0)
        self.private = private_test_names(inventory(EXPERIMENT / "hidden"))
        self.opening_ms = None
        self.starts = {}

    def refresh(self, *, final=False):
        for key, tail in self.tails.items():
            while True:
                more, lines = tail.read(final=final)
                for line in lines:
                    if item := json_object(line.decode("utf-8", errors="replace")):
                        self.private.update(private_session_ids(item))
                        if len(self.private) > 64:
                            raise LogProblem("other")
                        self.parsers[key].push(item)
                if not final or not more:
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

    def drain(self, timings, *, final=False):
        if self.opening_ms is None:
            return []
        private = sorted(self.private, key=lambda value: (-len(value), value))
        streams = []
        for key, parser in self.parsers.items():
            duration = integer(timings[key].get("ms"))
            batch = list(parser.drain(
                opening=self.opening_ms, start=self.starts.get(key),
                duration=duration if duration is not None and duration >= 0 else None,
                final=final, budget=None if final else 128,
            ))
            self.steps[key].extend(batch)
            if not final:
                streams.append([clean_step(step, private) for step in batch])
                self.published[key] += len(batch)
        return list(merge_corners(streams))

    def remainder(self):
        private = sorted(self.private, key=lambda value: (-len(value), value))
        return list(merge_corners(
            (clean_step(step, private) for step in self.steps[key][self.published[key]:])
            for key in self.steps
        ))

    def scan_artifacts(self):
        for pattern in ("stderr-*.txt", "patch-*.diff", "models-*.json", "version-*.txt", "result.json"):
            for path in self.directory.glob(pattern):
                tail = Tail(path)
                while tail.read(final=True)[0]:
                    pass
