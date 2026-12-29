import re
import shlex
from pathlib import PurePosixPath
from urllib.parse import urlsplit

# Split shell operators outside of quotes. The segments are only inspected as text.
SHELL_PARTS = re.compile(r"""'(?:[^']*)'|"(?:\\.|[^"\\])*"|\\.|[^'";&|()\n\\]+|[;&|()\n]+""")
OPERATOR = re.compile(r"[;&|()\n]+")
BLOCKED_HOSTS = {"198.18.0.1", "sprite.internal", "github.com", "gitlab.com", "bitbucket.org"}
FETCH_PROGRAMS = {"curl", "wget", "ssh", "scp", "sftp", "nc", "ncat", "http", "https", "gh", "glab"}
FETCH_OPTIONS_WITH_VALUES = {
    "-H", "--header", "-d", "--data", "--data-raw", "--data-binary", "--data-urlencode",
    "--post-data", "--referer", "-e", "--user-agent", "-A", "-o", "--output", "-O",
}


def unwrap(command):
    try:
        parts = shlex.split(command)
    except ValueError:
        return command
    if len(parts) == 3 and PurePosixPath(parts[0]).name in {"bash", "sh"} and parts[1] in {"-lc", "-c"}:
        return parts[2]
    return command


def commands(command):
    """Recognize ordinary shell command segments without running or expanding them."""
    try:
        shlex.split(command)
    except ValueError:
        return
    segment = []
    for part in [*SHELL_PARTS.findall(command), ";"]:
        if OPERATOR.fullmatch(part):
            if segment:
                parts = shlex.split("".join(segment), comments=True)
                if parts:
                    yield parts
                segment = []
        else:
            segment.append(part)


def invocation(parts):
    for index, token in enumerate(parts):
        if token not in {"env", "command", "exec", "time"} and not re.match(r"^[A-Za-z_]\w*=", token):
            return PurePosixPath(token).name, parts[index + 1:]
    return "", []


def runs_pytest(command):
    for parts in commands(command):
        name, args = invocation(parts)
        if name in {"pytest", "py.test"}:
            return True
        if re.fullmatch(r"python(?:3(?:\.\d+)?)?", name) and args[:2] == ["-m", "pytest"]:
            return True
    return False


def address_host(value):
    try:
        return urlsplit(value if "://" in value else "//" + value).hostname
    except ValueError:
        return None


def fetch_arguments(args):
    skip = False
    for arg in args:
        if skip:
            skip = False
        elif arg in FETCH_OPTIONS_WITH_VALUES:
            skip = True
        elif arg.startswith(("--url=", "--unix-socket=")):
            yield arg.split("=", 1)[1]
        elif not arg.startswith("-"):
            yield arg


def blocked_address(command):
    for parts in commands(unwrap(command)):
        name, args = invocation(parts)
        fetch = name in FETCH_PROGRAMS
        fetch |= name == "git" and bool(args) and args[0] in {"clone", "fetch", "pull", "ls-remote"}
        if fetch and any(
            (address_host(arg) or "").lower().rstrip(".") in BLOCKED_HOSTS or
            arg == "/.sprite" or arg.startswith("/.sprite/")
            for arg in fetch_arguments(args)
        ):
            return True
    return False
