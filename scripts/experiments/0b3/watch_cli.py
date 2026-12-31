"""Forward the CLI event stream and stop at its first reported retry or failure."""

import json
import subprocess
import sys


CLAUDE_TOOLS = {"Read", "Edit", "Write", "Glob", "Grep", "Bash"}
CLAUDE_SECURITY_PLUGIN = {
    "name": "cc-plugin-sec-default",
    "path": "builtin",
    "source": "cc-plugin-sec-default@builtin",
}


def claude_restricted(event):
    tools = event.get("tools")
    plugins = event.get("plugins")
    return (
        isinstance(tools, list)
        and len(tools) == len(CLAUDE_TOOLS)
        and all(isinstance(tool, str) for tool in tools)
        and set(tools) == CLAUDE_TOOLS
        and event.get("mcp_servers") == []
        and (
            plugins == []
            or (event.get("claude_code_version") == "2.1.286" and plugins == [CLAUDE_SECURITY_PLUGIN])
        )
    )


def usage_allowed(info, paid=False):
    """Whether Claude's usage status lets the fight go on. Anything unknown or contradictory means no.

    paid is True only if Johaan approved paid usage for this fight. A full plan limit is then fine, but only
    while Claude says that paid usage is both allowed and already in use.
    """
    if not isinstance(info, dict):
        return False
    status, flags = info.get("status"), (info.get("isUsingOverage", False), info.get("overageInUse", False))
    if status in ("allowed", "allowed_warning") and flags[0] is False and flags[1] is False:
        return True
    return (paid is True and status in ("allowed", "allowed_warning", "rejected")
            and info.get("overageStatus") in ("allowed", "allowed_warning")
            and flags[0] is True and flags[1] is True and info.get("overageDisabledReason") is None)


def should_stop(tool, event, paid=False):
    kind = event.get("type")
    if tool == "claude":
        if kind == "system" and event.get("subtype") == "init":
            return not claude_restricted(event)
        return (
            kind == "system" and event.get("subtype") == "api_retry"
            or kind == "assistant" and bool(event.get("error"))
            or kind == "rate_limit_event" and not usage_allowed(event.get("rate_limit_info"), paid)
        )
    return kind in {"error", "turn.failed"}


def main(tool, command):
    paid, tool = tool == "claude-paid", tool.removesuffix("-paid")
    with subprocess.Popen(command, stdout=subprocess.PIPE) as cli:
        try:
            for line in cli.stdout:
                sys.stdout.buffer.write(line)
                sys.stdout.buffer.flush()
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if isinstance(event, dict) and should_stop(tool, event, paid):
                    cli.kill()
                    return 77
            return cli.wait()
        finally:
            if cli.poll() is None:
                cli.kill()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2:]))
