"""Remove recognizable credentials from text without changing patch structure."""

import base64
import re
from collections import defaultdict
from pathlib import PurePosixPath

from .patches import HUNK, git_paths, header_path, patch_layout, patch_path, source_file, test_file

REDACTED = "[redacted]"
CODE_SUFFIXES = frozenset(".py .pyi .js .jsx .mjs .cjs .ts .tsx .go .rs .java .rb .c .h .cpp .cs".split())
KEY_MARKER = re.compile(r"-----(BEGIN|END) (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----")
# "tokenizer" and "secretary" are ordinary words.
SECRET_NAME = re.compile(r"password|passwd|pwd|secret(?!ar)|token(?!i[sz])|api[_-]?key|credentials", re.I)
ASSIGNMENT = re.compile(r"""["']?[ \t]*[:=][ \t]*""")
WORD = re.compile(r"[\w-]+")
HOME = re.compile(
    r"""(?:[A-Z]:[\\/]Users[\\/]|/(?:home|Users)/|/root(?=/|\b)|(?<![\w/])~(?=/))"""
    r"""[^\s"'`;,<>|)\]}]*""", re.I,
)
AUTH = re.compile(r"""(?<![^\s"'\x60;(])(?:--(?:proxy-)?user(?=[=\s])|-U|-u)(?:=|[ \t]+)?""")
EMAIL_WORD = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+")
DOMAIN = re.compile(r"[a-zA-Z0-9.-]+")
TOKEN = re.compile(r"[A-Za-z0-9_-]+")
TOKEN_PREFIX = re.compile(r"(?<![A-Za-z0-9_])(?:sk-(?:ant-)?|gh[pousr]_|github_pat_).{8}", re.A)
AUTH_TOKEN = re.compile(r"""\b(?:Bearer|FlyV1)[ \t]+[^\s"'\x60,;]+""", re.I)
LOGIN_HEADER = re.compile(
    r"""\b(authorization["']?[ \t]*[:=][ \t]*["'\x60]?)"""
    r"""(Basic|Digest|Token|ApiKey|Negotiate|NTLM|AWS4-HMAC-SHA256)[ \t]+[^\s"'\x60][^\n"'\x60]*""", re.I,
)
RAW_HEADER = re.compile(r"""\b(authorization:[ \t]*)(?!(?:Bearer|FlyV1)[ \t])[^\s"'\x60][^\n"'\x60]*""", re.I)
COOKIE = re.compile(r"""\b((?:set-)?cookie["']?[ \t]*:[ \t]*["'\x60]?)[^\s"'\x60=;:]++=[^\n"'\x60]*""", re.I)
BASIC = re.compile(r"\b(Basic[ \t]+)([A-Za-z0-9+/_-]{4,}={0,2})", re.I)
OPTION = re.compile(r"(?<![\w-])(--?[\w-]++)(?:=|[ \t]++)")
SSHPASS = re.compile(r"\bsshpass[ \t]+-p[ \t]*")
FLY_TOKEN = re.compile(r"[A-Za-z0-9_+/.=,-]+")


def replace_spans(text, spans):
    result = []
    last = 0
    for start, end, replacement in spans:
        result.extend((text[last:start], replacement, "\n" * text.count("\n", start, end)))
        last = end
    result.append(text[last:])
    return "".join(result)


def keys(text):
    start = None
    previous = 0
    for match in KEY_MARKER.finditer(text):
        if start is None and match[1] == "BEGIN":
            start = match.start()
        elif match[1] == "END":
            # A diff can start in the middle of a key and show only the end marker.
            yield previous if start is None else start, match.end(), "[redacted key]"
            previous = match.end()
            start = None
    if start is not None:
        yield start, len(text), "[redacted key]"


def quoted_end(text, start, quote, stop):
    index = start
    while index < stop:
        if text[index] == "\\":
            index += 2
        elif text.startswith(quote, index, stop):
            return index, True
        else:
            index += 1
    return stop, False


def string_delimiter(text, index, stop):
    if index < stop and text[index] in "'\"`":
        char = text[index]
        return char * 3 if text.startswith(char * 3, index, stop) else char
    return ""


def secret_assignment(text, name, stop):
    if not SECRET_NAME.search(name[0]):
        return None
    return ASSIGNMENT.match(text, name.end(), stop)


def annotated_value(text, start, stop):
    end = start
    while end < stop and (text[end].isalnum() or text[end] in "_.[] |,\t"):
        end += 1
    if text[end:end + 1] == "=" and end > start and text[start].isalpha():
        end += 1
        while end < stop and text[end] in " \t":
            end += 1
        return end
    return start


def assignment_spans(text, code, start=0, stop=None):
    stop = len(text) if stop is None else stop
    index = start
    while index < stop:
        char = text[index]
        separator = None
        if code and (quote := string_delimiter(text, index, stop)):
            start_value = index + len(quote)
            end, closed = quoted_end(text, start_value, quote, stop)
            name = WORD.fullmatch(text, start_value, end) if closed and len(quote) == 1 else None
            if name:
                separator = secret_assignment(text, name, stop)
            if not separator:
                yield from assignment_spans(text, False, start_value, end)
            index = end + len(quote) if closed else end
        elif code and (char == "#" or text.startswith("//", index)):
            end = text.find("\n", index, stop)
            end = stop if end < 0 else end
            yield from assignment_spans(text, False, index + 1, end)
            index = end
        elif match := WORD.match(text, index, stop):
            index = match.end()
            separator = secret_assignment(text, match, stop)
        else:
            index += 1

        if not separator:
            continue
        value = separator.end()
        if code and ":" in separator[0]:
            value = annotated_value(text, value, stop)
        if value >= stop or text.startswith(REDACTED, value):
            index = value
            continue
        start_value = value
        if code and text[value] in "rRuUbBfF":
            # Python string prefixes are adjacent to the opening delimiter.
            while start_value < min(value + 2, stop) and text[start_value] in "rRuUbBfF":
                start_value += 1
        if quote := string_delimiter(text, start_value, stop):
            start_value += len(quote)
            end, closed = quoted_end(text, start_value, quote, stop)
            if end > start_value:
                yield start_value, end, REDACTED
            index = end + len(quote) if closed else end
        elif not code:
            end = value
            while end < stop and not text[end].isspace() and text[end] not in ',;]}\'"\x60':
                end += 1
            if end > value:
                if text[end:end + 1] == "\n" and separator[0].lstrip("'\" \t").startswith(":") and text[value:end] in {"|", "|-", "|+", ">", ">-", ">+"}:
                    end = yaml_block_end(text, value, end, stop)
                yield value, end, REDACTED
                index = end


def yaml_block_end(text, start, end, stop):
    line_start = text.rfind("\n", 0, start) + 1
    indent = len(text[line_start:start]) - len(text[line_start:start].lstrip(" "))
    while end < stop:
        newline = text.find("\n", end, stop)
        if newline < 0:
            break
        next_end = text.find("\n", newline + 1, stop)
        next_end = stop if next_end < 0 else next_end
        line = text[newline + 1:next_end]
        if line.strip() and len(line) - len(line.lstrip(" ")) <= indent:
            break
        end = next_end
    return end


def shell_word_end(text, start, stop):
    index = start
    while index < stop and not text[index].isspace() and text[index] not in ";&|<>":
        if text[index] in "'\"`":
            end, closed = quoted_end(text, index + 1, text[index], stop)
            index = end + closed
        elif text[index] == "\\":
            index = min(index + 2, stop)
        else:
            index += 1
    return index


class OptionValues:
    """Find where option values end, for options asked about from left to right.

    An option can sit inside a quoted string, as in ["--token=x", "y"]. The quote after its value
    then closes that string and must not be read as opening a new one.
    """

    def __init__(self, text, code):
        self.text = text
        self.code = code
        self.index = 0  # Never inside a quoted string.
        self.line_end = -1
        self.close = -1

    def enclosing(self, target):
        """The quotes of the one-line string around target, or None."""
        text = self.text
        while self.index < target:
            char = text[self.index]
            if char == "\\":
                self.index += 2
                continue
            if char in "'\"`":
                if self.close < self.index:
                    if self.line_end < self.index:
                        self.line_end = text.find("\n", self.index)
                        self.line_end = len(text) if self.line_end < 0 else self.line_end
                    end, closed = quoted_end(text, self.index + 1, char, self.line_end)
                    self.close = end if closed else self.index
                if self.close >= target:
                    return self.index, self.close
                self.index = max(self.index, self.close)
            self.index += 1
        return None

    def end(self, option, start):
        """The end of the value at start, for the option that begins at option."""
        text = self.text
        quotes = self.enclosing(option)
        stop = quotes[1] if quotes else len(text)
        if start >= stop:
            return start
        if text[start - 1] in " \t":
            return shell_word_end(text, start, stop)
        if quotes and quotes[0] == option - 1:
            # The whole string is one argument, so its value can hold spaces.
            # In a shell, text right after the closing quote still belongs to the argument.
            word = stop if self.code or text[stop + 1:stop + 2] in tuple(",)]}") else (
                shell_word_end(text, stop + 1, len(text)))
            return word if word > stop + 1 else stop
        if option >= 2 and text[option - 2] == "\\" and text[option - 1] in "'\"`":
            end = text.find(text[option - 2:option], start, stop)
            if end >= 0:
                return end
        return shell_word_end(text, start, stop)


def secret_options(text, code):
    """The value after an option such as --password. In source, a plain word is probably prose."""
    index = 0
    values = OptionValues(text, code)
    while match := OPTION.search(text, index):
        index = match.end()
        if not (SECRET_NAME.search(match[1]) or match[1] == "--oauth2-bearer"):
            continue
        end = values.end(match.start(), index)
        value = text[index:end]
        prose = code and match[0][-1] != "=" and value.isalpha() and value.islower()
        if value and value[0] not in "-$" and not prose:
            yield index, end, REDACTED
            index = end


def sshpass_values(text, code):
    values = OptionValues(text, code)
    for match in SSHPASS.finditer(text):
        yield match.end(), values.end(match.start(), match.end()), REDACTED


def basic_login(match):
    """Redact a Basic login, but not the word Basic in a sentence."""
    data = match[2].rstrip("=").translate(str.maketrans("-_", "+/"))
    try:
        decoded = base64.b64decode(data + "=" * (-len(data) % 4), validate=True)
    except ValueError:
        return match[0]
    return match[1] + REDACTED if b":" in decoded else match[0]


def userinfo(text):
    index = 0
    while (scheme := text.find("://", index)) >= 0:
        start = scheme + 3
        index = start
        last_at = authority_at = -1
        authority_end = None
        while index < len(text) and not text[index].isspace() and text[index] not in "'\"`<>":
            if authority_end is None and text[index] in "/?#":
                authority_end = index
            if text[index] == "@":
                last_at = index
                if authority_end is None:
                    authority_at = index
            if text[index] == "\\" and text[index + 1:index + 2] in {"'", '"', "`"}:
                index += 1
            index += 1
        # An @ in a path is ordinary. It only ends a login when the address before the path holds one,
        # or cannot be a host and port, as when a password contains a slash.
        authority = text[start:authority_end or index]
        _, colon, port = authority.rpartition(":")
        malformed = colon and not port.isdigit() and not authority.endswith("]")
        if last_at >= start and (authority_at >= start or malformed):
            yield start, last_at, REDACTED


def user_options(text, code):
    index = 0
    values = OptionValues(text, code)
    while match := AUTH.search(text, index):
        start = match.end()
        index = max(start, values.end(match.start(), start))
        if start < index and (text[match.start():start].startswith(("--user", "--proxy-user"))
                              or ":" in text[start:index]):
            yield start, index, REDACTED


def emails(text):
    index = 0
    while match := EMAIL_WORD.search(text, index):
        index = match.end()
        local = match[0]
        trimmed = local.lstrip("+-'`")
        if index >= len(text) or text[index] != "@" or not trimmed[:1].isalnum():
            continue
        if domain := DOMAIN.match(text, index + 1):
            host = domain[0].rstrip(".")
            suffix = host.rpartition(".")[2]
            if "." in host and len(suffix) >= 2 and suffix.isascii() and suffix.isalpha():
                yield match.start() + len(local) - len(trimmed), index + 1 + len(host), "[redacted email]"
                index = domain.end()


def opaque_tokens(text):
    index = 0
    while match := TOKEN.search(text, index):
        start, index = match.span()
        word = match[0]
        if prefix := TOKEN_PREFIX.search(word):
            yield start + prefix.start(), index, REDACTED
        elif word.lower().startswith(("fo1_", "fm2_")):
            end = FLY_TOKEN.match(text, start).end()
            if end - start >= 12:
                yield start, end, REDACTED
                index = end
        elif word.startswith("eyJ") and len(word) > 3 and text[index:index + 1] == ".":
            middle = TOKEN.match(text, index + 1)
            if middle and text[middle.end():middle.end() + 1] == ".":
                final = TOKEN.match(text, middle.end() + 1)
                if final:
                    yield start, final.end(), REDACTED
                    index = final.end()


def private_spans(text, private_values):
    limits = {}
    for private in private_values:
        if not private:
            continue
        index = 0
        while (start := text.find(private, index)) >= 0:
            index = start + len(private)
            limits[start] = max(limits.get(start, 0), index)
    if not limits:
        return
    start = end = 0
    for index in range(len(text)):
        if index in limits:
            if index > end:
                if end > start:
                    yield start, end, REDACTED
                start = index
            end = max(end, limits[index])
    if end > start:
        yield start, end, REDACTED


def clean(text, private_values, code=False):
    text = replace_spans(text, private_spans(text, private_values))
    text = replace_spans(text, keys(text))
    text = replace_spans(text, user_options(text, code))
    text = replace_spans(text, secret_options(text, code))
    text = replace_spans(text, sshpass_values(text, code))
    text = replace_spans(text, userinfo(text))
    text = replace_spans(text, emails(text))
    text = replace_spans(text, opaque_tokens(text))
    text = LOGIN_HEADER.sub(lambda m: f"{m[1]}{m[2]} {REDACTED}", text)
    if not code:
        text = RAW_HEADER.sub(lambda m: m[0] if REDACTED in m[0] else m[1] + REDACTED, text)
    text = COOKIE.sub(lambda m: m[1] + REDACTED, text)
    text = BASIC.sub(basic_login, text)
    text = AUTH_TOKEN.sub(lambda m: m[0].split()[0] + " " + REDACTED, text)
    text = HOME.sub("[redacted home]", text)
    return replace_spans(text, assignment_spans(text, code))


def redact(value, private_values=(), *, code=False):
    private_values = tuple(private_values)
    if isinstance(value, str):
        return clean(value, private_values, code)
    if isinstance(value, list):
        return [redact(item, private_values, code=code) for item in value]
    if isinstance(value, dict):
        return {clean(key, private_values) if isinstance(key, str) else key:
                redact(item, private_values, code=code) for key, item in value.items()}
    return value


def clean_path(path, private_values):
    if path is None:
        return "/dev/null"
    safe = clean("/" + path, private_values).removeprefix("/") if not path.startswith("/") else clean(path, private_values)
    if test_file(path) != test_file(safe) or source_file(path) != source_file(safe):
        # Keep the classification used by line_counts even if the name itself is sensitive.
        safe = "tests/[redacted]" if test_file(path) else "[redacted]" if source_file(path) else "build/[redacted]"
    return safe or REDACTED


def path_argument(path):
    if any(char.isspace() or char in '\"\\' for char in path):
        return '"' + path.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return path


def clean_header(line, private_values):
    if line.startswith("diff --git "):
        paths = git_paths(line)
        safe = [path[:2] + clean_path(patch_path(path), private_values) if path.startswith(("a/", "b/"))
                else clean_path(patch_path(path), private_values) for path in paths]
        return line if list(paths) == safe else "diff --git " + " ".join(map(path_argument, safe))
    if line.startswith(("--- ", "+++ ")):
        path = header_path(line)
        safe = clean_path(path, private_values)
        raw, tab, timestamp = line[4:].partition("\t")
        if path is not None and safe != path:
            unquoted = raw.removeprefix('"')
            prefix = unquoted[:2] if unquoted.startswith(("a/", "b/")) else ""
            raw = path_argument(prefix + safe)
        return line[:4] + raw + tab + clean(timestamp, private_values)
    if line.startswith("index "):
        payload = line[6:]
        return line if clean(payload, private_values) == payload else "index 0000000..0000000"
    for prefix in ("rename from ", "rename to ", "copy from ", "copy to ", "Binary files "):
        if line.startswith(prefix):
            return prefix + clean(line[len(prefix):], private_values)
    return line


def redact_patch(patch, private_values=()):
    if patch is None:
        return None
    private_values = tuple(private_values)
    try:
        _, hunks = patch_layout(patch)
    except (ValueError, IndexError):
        return None  # An invalid diff cannot be safely published as a patch.
    lines = patch.split("\n")
    updates = defaultdict(set)
    files = {}
    hunk_rows = set()
    for change, rows in hunks:
        hunk_rows.update(rows)
        _, old, new = files.setdefault(id(change), (change, [], []))
        old.extend(i for i in rows if lines[i][0] != "+")
        new.extend(i for i in rows if lines[i][0] != "-")
    for change, old, new in files.values():
        for path, rows in ((change.old, old), (change.new, new)):
            if not rows:
                continue
            code = bool(path and PurePosixPath(path).suffix in CODE_SUFFIXES)
            sanitized = clean("\n".join(lines[i][1:] for i in rows), private_values, code)
            for index, line in zip(rows, sanitized.split("\n"), strict=True):
                if line != lines[index][1:]:
                    updates[index].add(line)
    for index, replacements in updates.items():
        lines[index] = lines[index][0] + (replacements.pop() if len(replacements) == 1 else REDACTED)
    for index, line in enumerate(lines):
        if index in hunk_rows:
            continue
        if match := HUNK.match(line):
            lines[index] = match[0] + clean(line[match.end():], private_values)
        else:
            lines[index] = clean_header(line, private_values)
    return "\n".join(lines)
