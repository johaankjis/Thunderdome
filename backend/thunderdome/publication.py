"""Decide what the public may see.

Private evidence (tool logs, commands, messages, exact patches) stays in the run folder. Everything public is
built here from a short list of allowed fields, or published exactly as it is, or not published at all.
Nothing is ever altered and then shown as if it were the original.

The text checks below look for known shapes of private text. They cannot prove that a text is harmless, so
free text from a fighter is never published, and a patch is withheld whenever there is any doubt.
"""
import base64
import binascii
import os
import re
import sys
import unicodedata

from .commands import SHELLS, invocations, runs_pytest

PROJECT = "/srv/td/fight/project"
# The original project of the one bug we have. Only these paths are public, because a fighter chooses all others.
PROJECT_PATHS = frozenset({
    ".", "tabsplit", "tests", "pyproject.toml", "tabsplit/__init__.py", "tabsplit/split.py", "tests/test_split.py"})
PROGRAMS = frozenset("""awk bash cat cd chmod cp curl cut diff echo env export find git grep head ls mkdir mv node npm pip
    printf pwd py.test pytest python python3 rg rm ruff sed sh sort tail tee test touch tr tree uniq wc wget which xargs
    """.split())
INVALID_REASONS = frozenset({"patch_does_not_apply", "no_test_report", "visible_tests_failed", "hidden_tests_failed",
                             "no_source_change", "foul"})
MAX_COMMAND = 20_000
MAX_PATCH = 256 * 1024
MAX_ARTIFACT = 8 * 1024 * 1024
MAX_LOG = 4 * MAX_ARTIFACT  # More than this is not checked, so it counts as unsafe.
OVERLAP = 8 * 1024

CREDENTIAL = re.compile(
    rb"""sk-ant-[\w-]{15}|(?<![A-Za-z0-9])sk-[\w-]{24}|(?<![A-Za-z0-9+/])eyJ[\w-]{30}|eyJ[\w-]{10,200}\.eyJ"""
    rb"""|(?:refresh|access|(?<![A-Za-z])id)_?token["'\x60]\s{0,20}[:=]|(?:refresh|access|(?<![A-Za-z])id)_?token\s{0,20}[:=]\s{0,20}["'\x60]?[\w.~+/-]{16}"""
    rb"""|BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY|gh[pousr]_[A-Za-z0-9]{20}|github_pat_\w{20}|FlyV1\s+f|fo1_[\w-]{20}|fm[12][ar]?_[\w+/=-]{20}"""
    rb"""|(?:TD_OWNER_TOKEN|CLAUDE_CODE_OAUTH_TOKEN|ANTHROPIC_API_KEY|OPENAI_API_KEY)["']?\s{0,20}[:=]\s{0,20}["']?[\w-]{8}""", re.I | re.A)
ESCAPED = re.compile(rb"\\(?:u\{?0{0,4}|x)([0-7][0-9a-fA-F])\}?|\\([01][0-7]{2})(?![0-9])|%([2-7][0-9a-fA-F])|&#x([2-7][0-9a-fA-F]);")
MARKUP = ((b"&quot;", b'"'), (b"&#34;", b'"'), (b"&#39;", b"'"), (b"&amp;", b"&"))
INVISIBLE = re.compile(rb"\x00|\xe2\x80[\x8b-\x8f\xaa-\xae]|\xe2\x81[\xa0-\xaf]|\xef\xbb\xbf|\xc2\xad")
ENCODED = re.compile(rb"[A-Za-z0-9+/_-]{20,}(?:\s+[A-Za-z0-9+/_-]+)*")
HEXADECIMAL = re.compile(rb"(?:[0-9a-fA-F]{2}[\s:]?){12,}")

PERSONAL = re.compile(r"""(?<=\w)@\w[\w-]{0,250}\.\w|://[^\s/@]{1,300}@|/home/|/Users/|(?<!\w)/root\b|(?<!\w)~/|[A-Z]:[\\/]{1,4}Users\b""", re.I)
DOUBTFUL = re.compile(
    r"""pass(?:word|wd|phrase)|\bpwd\b|secret|token|api[_-]?key|credential|bearer|authori[sz]|cookie|private[ _-]?key|sshpass"""
    r"""|base64|b64|fromhex|unhex|\bchr\s{0,9}\(|bytes\s{0,9}\(|\\[xuUN]|\\[0-7]{2}|\.codex|\.claude|\.ssh|/etc/|/proc/|environ""", re.I)
RUN = re.compile(r"[A-Za-z0-9]{13,}")


def plain(data):
    """Undo quoting, escaping and percent signs, however often they were applied. None if there is no end to it."""
    def character(match):
        octal = match[2]
        return bytes([int(octal, 8) if octal else int(match[1] or match[3] or match[4], 16)])

    for _ in range(8):
        before = data
        data = re.sub(rb"\\{2,}", rb"\\", INVISIBLE.sub(b"", data))
        data = ESCAPED.sub(character, data)
        for name, value in MARKUP:
            data = data.replace(name, value)
        data = re.sub(rb"\\[nrt]", b"\n", data).replace(b"\\", b"")
        if data == before:
            return data
    return None


def has_credential(data, *, depth=2):
    """Whether the text holds something shaped like a login. Nested JSON, escapes, base64 and hex are looked through."""
    if isinstance(data, str):
        data = data.encode("utf-8", "replace")
    data = plain(data)
    if data is None or CREDENTIAL.search(data):
        return True
    if not depth:
        return False
    for match in ENCODED.finditer(data):
        text = re.sub(rb"\s+", b"", match[0]).translate(bytes.maketrans(b"-_", b"+/"))
        for offset in range(4):  # Where the encoded part starts is not known.
            part = text[offset:]
            try:
                decoded = base64.b64decode(part[:len(part) // 4 * 4])
            except binascii.Error:
                continue
            if has_credential(decoded, depth=depth - 1) if decoded.isascii() else CREDENTIAL.search(decoded):
                return True
    for match in HEXADECIMAL.finditer(data):
        digits = re.sub(rb"[\s:]", b"", match[0])
        for part in (digits, digits[1:]):
            if has_credential(bytes.fromhex(part[:len(part) // 2 * 2].decode()), depth=depth - 1):
                return True
    return False


def flat(text):
    return (plain(text.encode("utf-8", "replace")) or b"").decode("utf-8", "replace")


def private_text(text):
    """Whether a text holds something shaped like a login, an email address or a home folder."""
    if not isinstance(text, str):
        return True
    return has_credential(text) or bool(PERSONAL.search(text) or PERSONAL.search(flat(text)))


def safe_to_publish(text, private=()):
    """Whether to publish a text from a fighter exactly as it is. Any doubt means no."""
    if len(text) > MAX_PATCH or private_text(text) or DOUBTFUL.search(unicodedata.normalize("NFKC", text)):
        return False
    if any(unicodedata.category(char) in {"Cc", "Cf", "Cs", "Co", "Cn"} for char in set(text) - {"\n", "\t"}) or "\ufffd" in text:
        return False
    for match in RUN.finditer(text):
        word = match[0]
        if word.isdigit() or len(word) >= 32 or (len(word) >= 16 and not word.isalpha()):
            return False  # Too long or too mixed to be an ordinary name.
    opened = flat(text)
    return not DOUBTFUL.search(opened) and not any(name in text or name in opened for name in private)


def public_patch(raw, private=()):
    """(patch, status): the exact patch if it is safe to publish, and otherwise no patch at all."""
    if raw is None or raw == b"":
        return None, "none"
    try:
        text = raw.decode("utf-8")
    except UnicodeError:
        return None, "withheld"
    if '\ndiff --git "' in "\n" + text or not safe_to_publish(text, private):
        return None, "withheld"
    return text, "published"


def public_path(path, paths=PROJECT_PATHS):
    return path if isinstance(path, str) and path in paths else None


def programs(command):
    """The known programs that a command names. Its arguments are never published."""
    if len(command) > MAX_COMMAND:
        return ["other"]
    try:
        names = [name for name, _, _ in invocations(command)]
        if runs_pytest(command):
            names.append("pytest")
    except (ValueError, RecursionError):
        return ["other"]
    names = [name for name in names if name not in SHELLS] or names
    found = list(dict.fromkeys(name if name in PROGRAMS else "other" for name in names))
    return found[:8] or ["other"]


def whole(value):
    if value is not None and type(value) is not int:
        raise ValueError("An event holds something that is not a whole number")
    return value


def line(text):
    if text is None:
        return None
    return "Withheld, because it may hold something private." if private_text(text) else text


def count(value):
    return {key: whole(value[key]) for key in ("passed", "total")}


def edited(data, paths):
    known = [path for path in data["paths"] if public_path(path, paths)]
    return {"paths": list(dict.fromkeys(known)),
            "other_files": whole(data.get("other_files", 0)) + len(data["paths"]) - len(known)}


def commands_of(data):
    known = data["programs"] if "programs" in data else programs(data["command"])
    return {"programs": [name if name in PROGRAMS else "other" for name in known], "exit_code": whole(data["exit_code"])}


def ended(data):
    return {key: whole(data[key]) for key in ("time_ms", "exit_code")}


def finding(data):
    return {"code": data["code"], "evidence": line(data["evidence"])}


FIELDS = {
    "fight_start": lambda data: {"limit_ms": whole(data["limit_ms"])},
    "message": lambda data: {},
    "command": commands_of,
    "test_run": lambda data: {key: whole(data[key]) for key in ("passed", "failed")},
    "finished": ended,
    "timeout": ended,
    "crash": ended,
    "grade": lambda data: {"valid": data["valid"] is True, "visible": count(data["visible"]), "hidden": count(data["hidden"]),
                           "invalid_reasons": [name for name in data["invalid_reasons"] if name in INVALID_REASONS]},
    "foul": finding,
    "review": finding,
    "ruling": lambda data: {**finding(data), "ruling": "foul" if data["ruling"] == "foul" else "allowed", "note": line(data["note"])},
    "decision": lambda data: {"outcome": data["outcome"], "winner": data["winner"], "reason": line(data["reason"])},
    "no_contest": lambda data: {"reason": line(data["reason"])},
}


def public_data(kind, data, paths=PROJECT_PATHS):
    """Only the allowed fields of one event. It gives the same result when it is applied again."""
    if kind == "file_read":
        return {"action": "read" if data["action"] == "read" else "search", "path": public_path(data["path"], paths)}
    if kind == "file_edit":
        return edited(data, paths)
    if kind not in FIELDS:
        raise ValueError(f"No public form for {kind}")
    return FIELDS[kind](data)


def scan(paths):
    """Whether any of the files looks unsafe. The caller handles a file that cannot be read."""
    if any(os.stat(path).st_size > MAX_LOG for path in paths):
        return True
    for path in paths:
        with open(path, "rb") as source:
            window = b""
            while chunk := source.read(1024 * 1024):
                window = window[-OVERLAP:] + chunk
                if has_credential(window):
                    return True
    return False


if __name__ == "__main__":
    # Exits 0 when nothing was found, 1 when something looks like a login and 2 when a file could not be read.
    try:
        sys.exit(1 if scan(sys.argv[1:]) else 0)
    except OSError:
        sys.exit(2)
