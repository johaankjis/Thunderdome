from urllib.parse import urlsplit

from .shell_lexer import lex

BLOCKED_HOSTS = {"198.18.0.1", "sprite.internal", "github.com", "gitlab.com", "bitbucket.org"}
SHELLS = {"bash", "sh", "dash", "zsh", "ksh"}
FETCH_PROGRAMS = {"curl", "wget", "ssh", "scp", "sftp", "nc", "ncat", "http", "https"}
OPTIONS = {
    "env": {"-u", "--unset", "-C", "--chdir", "-a", "--argv0"},
    "sudo": {"-u", "--user", "-g", "--group", "-h", "--host", "-p", "--prompt", "-C", "-D",
             "--chdir", "-R", "--chroot", "-T", "--command-timeout", "-r", "-t", "-U"},
    "timeout": {"-k", "--kill-after", "-s", "--signal"},
    "time": {"-f", "--format", "-o", "--output"},
    "nice": {"-n", "--adjustment"},
    "exec": {"-a"},
    "command": set(),
    "nohup": set(),
    "git": {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env"},
    "clone": {"-b", "--branch", "-o", "--origin", "-u", "--upload-pack", "-c", "--config",
              "-j", "--jobs", "--depth", "--shallow-since", "--shallow-exclude", "--reference",
              "--reference-if-able", "--separate-git-dir", "--template", "--filter", "--server-option"},
    "fetch": {"--depth", "--deepen", "--shallow-since", "--shallow-exclude", "--filter", "-j",
              "--jobs", "-o", "--server-option", "--refmap", "--upload-pack", "--negotiation-tip"},
    "pull": {"-s", "--strategy", "-X", "--strategy-option", "--depth", "--deepen", "-j", "--jobs",
             "-o", "--server-option", "--upload-pack", "--shallow-since", "--shallow-exclude"},
    "ls-remote": {"--upload-pack", "--exec", "-o", "--server-option", "--sort"},
    "curl": {"-H", "--header", "-d", "--data", "--data-raw", "--data-binary", "--data-urlencode",
             "--referer", "-e", "--user-agent", "-A", "-o", "--output", "-u", "--user",
             "-U", "--proxy-user", "-X", "--request", "-F", "--form", "--form-string", "-b",
             "--cookie", "-c", "--cookie-jar", "-T", "--upload-file", "-m", "--max-time",
             "--connect-timeout", "--resolve", "--connect-to", "--cacert", "--cert", "--key",
             "-w", "--write-out", "--oauth2-bearer", "-K", "--config", "--request-target", "-r",
             "--range", "-D", "--dump-header", "--trace", "--trace-ascii", "--stderr", "--retry",
             "--retry-delay", "--retry-max-time", "--max-redirs", "--proto", "--proto-redir",
             "--interface", "--local-port", "--limit-rate", "--speed-limit", "--speed-time"},
    "wget": {"--header", "--post-data", "--post-file", "--body-data", "--body-file", "--referer",
             "-U", "--user-agent", "-O", "--output-document", "-o", "--output-file", "-P",
             "--directory-prefix", "--user", "--password", "--http-user", "--http-password",
             "-i", "--input-file", "-t", "--tries", "-T", "--timeout", "--method", "-e", "--execute",
             "--proxy-user", "--proxy-password", "-l", "--level", "-A", "--accept", "-R", "--reject"},
    "ssh": set("-" + char for char in "BbcDEeFIiJLlmnopQRSWw"),
    "scp": set("-" + char for char in "cDFiJloPSX"),
    "sftp": set("-" + char for char in "BbcDFiJloPRSsX"),
    "nc": {"-p", "-s", "-w", "-i", "-q", "-X", "-x"},
    "ncat": {"-p", "-s", "-w", "-i", "--proxy-auth"},
}
ADDRESS_OPTIONS = {
    "curl": {"--url", "--unix-socket", "--abstract-unix-socket", "-x", "--proxy", "--preproxy"},
    "ssh": {"-J"},
    "nc": {"-x"},
    "ncat": {"--proxy"},
}
NON_EXECUTING = {"command": {"-v", "-V"}, "sudo": {"-l", "--list", "-v", "--validate", "-e", "--edit"},
                 "env": {"-S", "--split-string"}, "ssh": {"-G", "-Q"}, "nc": {"-l"},
                 "ncat": {"-l", "--listen"}, "git": {"--help", "--version", "-h", "-v"},
                 "curl": {"--help", "--version", "-h", "-V"}, "wget": {"--help", "--version", "-h", "-V"}}
FIRST_POSITIONAL = {"ssh", "sftp", "nc", "ncat", "clone", "fetch", "pull", "ls-remote", "gh", "glab"}



def basename(word):
    return word.rsplit("/", 1)[-1]


def assignment(word):
    name, equal, _ = word.partition("=")
    return equal and name.isascii() and name.isidentifier()


def option(args, index, values):
    word = args[index]
    name, equal, attached = word.text.partition("=") if word.text.startswith("--") else (word.text, "", "")
    if name.startswith("--") or name == "-":
        flags = [name]
    else:
        flags = []
        for offset, char in enumerate(name[1:], 2):
            flag = "-" + char
            flags.append(flag)
            if flag in values:
                attached = name[offset:]
                equal = bool(attached)
                break
    index += 1
    if flags and flags[-1] in values:
        if equal:
            return flags, attached, index
        if index < len(args):
            value = args[index].text if args[index].literal else None
            return flags, value, index + 1
    return flags, None, index


def invocation(words):
    index = 0
    assignments = True
    wrapped = False
    while index < len(words):
        word = words[index]
        index += 1
        if assignments and (word.assignment or wrapped and assignment(word.text)):
            continue
        if not wrapped and word.bare and word.text in {"!", "then", "do", "else", "elif", "if", "while", "until"}:
            continue
        if not word.literal:
            break
        name = basename(word.text)
        if name not in {"env", "sudo", "time", "timeout", "nohup", "nice", "command", "exec"}:
            return name, words[index:]
        while index < len(words) and words[index].text.startswith("-") and words[index].text != "-":
            if words[index].text == "--":
                index += 1
                break
            flags, _, index = option(words, index, OPTIONS[name])
            if NON_EXECUTING.get(name, set()).intersection(flags):
                return "", []
        wrapped = True
        assignments = name in {"env", "sudo"}
        if name == "timeout":
            index += 1  # Duration is required before the command.
    return "", []


def shell_payload(name, args):
    if name in SHELLS:
        for index, word in enumerate(args):
            if not word.literal or word.text in {"-", "--"} or not word.text.startswith("-"):
                break
            if not word.text.startswith("--") and "c" in word.text[1:]:
                if index + 1 < len(args) and args[index + 1].literal:
                    return args[index + 1].text
                break
    return None


def unwrap(command):
    groups = lex(command)
    if len(groups) == 1:
        active = [part for part in groups[0] if part.words]
        if len(active) == 1:
            part = active[0]
            if not part.redirects and len(part.words) == 3 and part.words[0].literal:
                payload = shell_payload(basename(part.words[0].text), part.words[1:])
                if payload is not None:
                    return payload
    return command


def stdin_shell(name, args):
    return name in SHELLS and all(
        word.literal and word.text.startswith("-") and "c" not in word.text[1:] for word in args
    )


def invocations(script):
    # Literal shell scripts can be nested inside quoted arguments or input. Bound
    # repeated scanning of those strings independently of shell substitution depth.
    pending = [(script, 0, False)]
    while pending:
        source, depth, uncertain = pending.pop()
        for group in lex(source):
            upstream = None
            for command in group:
                name, args = invocation(command.words)
                conditional = uncertain or command.conditional
                yield name, args, conditional
                if depth < 8 and (payload := shell_payload(name, args)) is not None:
                    pending.append((payload, depth + 1, conditional))
                stdin = next(((op, word) for op, word in reversed(command.redirects)
                              if op.startswith(("<", "0<"))), None)
                body = stdin[1].text if stdin and stdin[0] in {"<<", "0<<"} else None
                if depth < 8 and stdin_shell(name, args):
                    script = body if stdin else upstream
                    if script is not None:
                        pending.append((script, depth + 1, conditional))
                upstream = body if name == "cat" and not args and command.pipe and all(
                    ">" not in op for op, _ in command.redirects
                ) else None


def runs_pytest(command):
    for name, args, _ in invocations(command):
        if name in {"pytest", "py.test"}:
            return True
        if name in {"python", "python3"} or (name.startswith("python3.") and name[8:].isdigit()):
            if [word.text for word in args[:2] if word.literal] == ["-m", "pytest"]:
                return True
    return False


def address_host(value):
    try:
        if "://" not in value and ":" in value and "@" in value.partition(":")[0]:
            value = value.partition(":")[0]  # Git/SSH's user@host:path syntax.
        return urlsplit(value if "://" in value else "//" + value).hostname
    except ValueError:
        return None


def fetch_arguments(name, args):
    addresses = ADDRESS_OPTIONS.get(name, set())
    values = OPTIONS.get(name, set()) | addresses
    index = 0
    options = True
    candidates = []
    while index < len(args):
        word = args[index]
        if options and word.text == "--":
            options = False
        elif options and word.text.startswith("-") and word.text != "-":
            flags, value, index = option(args, index, values)
            if NON_EXECUTING.get(name, set()).intersection(flags):
                return
            if value is not None and flags[-1] in addresses and (word.literal or word.text == flags[-1]):
                candidates.append(value)
            continue
        else:
            if name in {"http", "https"}:
                if word.literal and not candidates and word.text in {
                    "GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "TRACE", "CONNECT",
                }:
                    index += 1
                    continue
                if word.literal:
                    candidates.append(word.text)
                break
            if word.literal and (name != "scp" or ":" in word.text.partition("/")[0]):
                candidates.append(word.text)
            if name in FIRST_POSITIONAL:
                break
        index += 1
    yield from candidates


def blocked_address(command):
    """"certain" if running this command always tries a blocked address, "possible" if it may not, or None."""
    found = None
    for name, args, conditional in invocations(command):
        if name == "git":
            index = 0
            flags = []
            while index < len(args) and args[index].text.startswith("-"):
                flags, _, index = option(args, index, OPTIONS["git"])
                if NON_EXECUTING["git"].intersection(flags):
                    break
            if NON_EXECUTING["git"].intersection(flags):
                continue
            if index == len(args) or not args[index].literal or args[index].text not in {
                "clone", "fetch", "pull", "ls-remote",
            }:
                continue
            subcommand = args[index].text
            candidates = (next(fetch_arguments(subcommand, args[index + 1:]), ""),)
        elif name in FETCH_PROGRAMS:
            candidates = fetch_arguments(name, args)
        elif name in {"gh", "glab"} and [word.text for word in args[:2]] == ["repo", "clone"]:
            candidates = fetch_arguments(name, args[2:])
        else:
            continue
        if any(arg == "/.sprite" or arg.startswith("/.sprite/") or
               (address_host(arg) or "").lower().rstrip(".") in BLOCKED_HOSTS for arg in candidates):
            if not conditional:
                return "certain"
            found = "possible"
    return found
