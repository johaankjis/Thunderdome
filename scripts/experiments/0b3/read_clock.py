"""read_clock.py RUN_DIR CORNER < STREAM: pass on a fighter's events and save what td-clock measured.

TD_CLOCK_SECRET names the lines td-clock wrote. Exits 1 if the stream ended before the clock stopped, which means
the connection was lost and nobody knows how long the fighter took.
"""
import json
import os
import pathlib
import sys
import time


def save(path, item):
    temporary = path.with_name("." + path.name)
    temporary.write_text(json.dumps(item) + "\n")
    temporary.replace(path)


def main(run, corner):
    secret = os.environ["TD_CLOCK_SECRET"]
    start = None
    for line in sys.stdin.buffer:
        if secret.encode() in line:
            mark = json.loads(line)
            if mark["event"] == "start":
                start = time.time_ns() // 1_000_000
                save(run / f"start-{corner}.json", {"start_ms": start})
            else:
                save(run / f"clock-{corner}.json",
                     {"start_ms": start, **{key: mark[key] for key in ("ms", "exit", "timed_out")}})
                return 0
        elif line.strip():
            sys.stdout.buffer.write(line)
            sys.stdout.buffer.flush()
    return 1


if __name__ == "__main__":
    sys.exit(main(pathlib.Path(sys.argv[1]), sys.argv[2]))
