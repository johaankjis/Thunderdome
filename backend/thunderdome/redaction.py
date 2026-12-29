import re

REPLACEMENTS = (
    (r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----[\s\S]*?(?:-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----|\Z)", "[redacted key]"),
    (r"(?i)\bBearer\s+[^\s\"'\x60,;]+", "Bearer [redacted]"),
    (r"\b(?:sk-(?:ant-)?|gh[pousr]_|github_pat_)[A-Za-z0-9_-]{8,}", "[redacted]"),
    (r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", "[redacted]"),
    (r"(?i)\b(?:fo1_|fm2_|FlyV1\s+)[A-Za-z0-9_+/.=,-]{8,}", "[redacted]"),
    (r"(?i)\b([a-z][a-z0-9+.-]*://)[^\s/@\"'\x60]+@", r"\1[redacted]@"),
    (r"""(?<!\S)(-u[ \t]+|--user(?:=|[ \t]+))(?:"[^"\n]*:[^"\n]*"|'[^'\n]*:[^'\n]*'|[^\s:"']+:\S+)""", r"\1[redacted]"),
    (r"(?i)[A-Z0-9][A-Z0-9.!#$%&'*+/=?^_`{|}~-]*@[A-Z0-9.-]+\.[A-Z]{2,}", "[redacted email]"),
    (r"""(?ix)(?:[A-Z]:[\\/]Users[\\/]|/(?:home|Users)/|/root(?=/|\b)|(?<![\w/])~(?=/))
     [^\s\"'\x60;,<>|)\]}]*""", "[redacted home]"),
)

SECRET_NAME = r"""(?ix)(\b[\w-]*(?:password|passwd|pwd|secret|token|api[_-]?key|credentials)[\w-]*["']?[ \t]*[:=][ \t]*)
                  (?!["']?\[redacted)"""
QUOTED = r""""[^"\n]+"|'[^'\n]+'"""
ASSIGNED = (SECRET_NAME + rf"(?:{QUOTED}|[^\s,;\]}}]+)", r"\1[redacted]")
# In program code an unquoted value is a name, a type or a call. A secret there needs quotes.
ASSIGNED_IN_CODE = (SECRET_NAME + rf"(?:{QUOTED})", r'\1"[redacted]"')
CODE_FILE = re.compile(r"\.(?:py|pyi|js|jsx|mjs|cjs|ts|tsx|go|rs|java|rb|c|h|cpp|cs)\"?$")


def redact_patch(patch, private_values=()):
    """Redact each file of a patch without damaging ordinary code."""
    if patch is None:
        return None
    sections = re.split(r"(?m)^(?=diff --git )", patch)
    return "".join(
        redact(section, private_values, code=bool(CODE_FILE.search(section.split("\n", 1)[0])))
        for section in sections
    )


def redact(value, private_values=(), *, code=False):
    if isinstance(value, str):
        for pattern, replacement in (*REPLACEMENTS, ASSIGNED_IN_CODE if code else ASSIGNED):
            value = re.sub(pattern, replacement, value)
        for private in private_values:
            value = value.replace(private, "[redacted]")
        return value
    if isinstance(value, list):
        return [redact(item, private_values, code=code) for item in value]
    if isinstance(value, dict):
        return {key: redact(item, private_values, code=code) for key, item in value.items()}
    return value
