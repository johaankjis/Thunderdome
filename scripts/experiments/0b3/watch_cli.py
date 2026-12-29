"""Forward the CLI event stream and stop at its first reported retry or failure."""

import json
import subprocess
import sys


CLAUDE_TOOLS = {"Read", "Edit", "Write", "Glob", "Grep", "EndConversation"}


def claude_restricted(event):
    tools = event.get("tools")
    return (
        isinstance(tools, list)
        and {"Read", "Edit"}.issubset(tools)
        and all(tool in CLAUDE_TOOLS for tool in tools)
        and event.get("mcp_servers") == []
        and not event.get("plugins")
    )


def should_stop(tool, event):
    kind = event.get("type")
    if tool == "claude":
        if kind == "system" and event.get("subtype") == "init":
            return not claude_restricted(event)
        return (
            kind == "system" and event.get("subtype") == "api_retry"
            or kind == "assistant" and bool(event.get("error"))
            or kind == "rate_limit_event" and event.get("rate_limit_info", {}).get("status") == "rejected"
        )
    return kind in {"error", "turn.failed"}


def main(tool, command):
    with subprocess.Popen(command, stdout=subprocess.PIPE) as cli:
        try:
            for line in cli.stdout:
                sys.stdout.buffer.write(line)
                sys.stdout.buffer.flush()
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if isinstance(event, dict) and should_stop(tool, event):
                    cli.kill()
                    return 77
            return cli.wait()
        finally:
            if cli.poll() is None:
                cli.kill()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2:]))
