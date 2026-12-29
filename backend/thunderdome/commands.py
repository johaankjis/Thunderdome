import re
import shlex
from pathlib import PurePosixPath
from urllib.parse import urlsplit

# Split shell operators outside of quotes. The segments are only inspected as text.
# A comment starts at a # that begins a word.
SHELL_PARTS = re.compile(
    r"""(?P<comment>(?<![^\s;&|()])\#[^\n]*)|'[^']*'|"(?:\\.|[^"\\])*"|\\.|"""
    r"""(?:[^'";&|()\n\\#]|(?<=[^\s;&|()])\#)+|[;&|()\n]+""", re.S,
)
HEREDOC = re.compile(r"""<<-?[ \t]*(['"]?)(\w+)\1([^\n]*)\n.*?^[ \t]*\2[ \t]*$""", re.S | re.M)
OPERATOR = re.compile(r"[;&|()\n]+")
BLOCKED_HOSTS = {"198.18.0.1", "sprite.internal", "github.com", "gitlab.com", "bitbucket.org"}
FETCH_PROGRAMS = {"curl", "wget", "ssh", "scp", "sftp", "nc", "ncat", "http", "https", "gh", "glab"}
# Options whose value is not an address the program contacts.
VALUE_OPTIONS = {
    "curl": {"-H", "--header", "-d", "--data", "--data-raw", "--data-binary", "--data-urlencode",
             "--referer", "-e", "--user-agent", "-A", "-o", "--output"},
    "wget": {"--header", "--post-data", "--referer", "-U", "--user-agent", "-O", "--output-document",
             "-o", "--output-file", "-P"},
}
GIT_VALUE_OPTIONS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env"}
WRAPPERS = {"env", "command", "exec", "time", "sudo", "nohup", "timeout"}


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
    command = HEREDOC.sub(r"\3", command)
    matches = list(SHELL_PARTS.finditer(command))
    if sum(len(match[0]) for match in matches) != len(command):
        return  # An unclosed quote, so the command could not have run as written.
    segment = []
    for part in [*(match[0] for match in matches if not match["comment"]), ";"]:
        if OPERATOR.fullmatch(part):
            if segment:
                parts = shlex.split("".join(segment))
                if parts:
                    yield parts
                segment = []
        else:
            segment.append(part)


def invocation(parts):
    for index, token in enumerate(parts):
        if token not in WRAPPERS and not re.match(r"[A-Za-z_]\w*=|-|\d+(?:\.\d+)?[smhd]?$", token):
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


def git_subcommand(args):
    """Drop the options that may come before a Git subcommand."""
    args = list(args)
    while args and args[0].startswith("-"):
        args = args[2:] if args[0] in GIT_VALUE_OPTIONS else args[1:]
    return args


def fetch_arguments(name, args):
    skip = False
    for arg in args:
        if skip:
            skip = False
        elif arg in VALUE_OPTIONS.get(name, ()):
            skip = True
        elif arg.startswith(("--url=", "--unix-socket=")):
            yield arg.split("=", 1)[1]
        elif not arg.startswith("-"):
            yield arg


def blocked_address(command):
    for parts in commands(unwrap(command)):
        name, args = invocation(parts)
        fetch = name in FETCH_PROGRAMS
        if name == "git":
            args = git_subcommand(args)
            fetch = args[:1] in (["clone"], ["fetch"], ["pull"], ["ls-remote"])
        if fetch and any(
            (address_host(arg) or "").lower().rstrip(".") in BLOCKED_HOSTS or
            arg == "/.sprite" or arg.startswith("/.sprite/")
            for arg in fetch_arguments(name, args)
        ):
            return True
    return False
