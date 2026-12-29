import re

REPLACEMENTS = (
    (r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----[\s\S]*?(?:-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----|\Z)", "[redacted key]"),
    (r"(?i)\bBearer\s+[^\s\"'\x60,;]+", "Bearer [redacted]"),
    (r"\b(?:sk-(?:ant-)?|gh[pousr]_|github_pat_)[A-Za-z0-9_-]{8,}", "[redacted]"),
    (r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", "[redacted]"),
    (r"(?i)\b(?:fo1_|fm2_|FlyV1\s+)[A-Za-z0-9_+/.=,-]{8,}", "[redacted]"),
    (r"""(?ix)
     (\b[\w-]*(?:password|passwd|pwd|secret|token|api[_-]?key|credentials)[\w-]*["']?\s*[:=]\s*)
     (?!\[redacted)(?:"[^"\n]*"|'[^'\n]*'|[^\s,;\]}]+)
     """, r"\1[redacted]"),
    (r"(?i)[A-Z0-9][A-Z0-9.!#$%&'*+/=?^_`{|}~-]*@[A-Z0-9.-]+\.[A-Z]{2,}", "[redacted email]"),
    (r"""(?ix)(?:[A-Z]:[\\/]Users[\\/]|/(?:home|Users)/|/root(?=/|\b)|(?<![\w/])~(?=/))
     [^\s\"'\x60;,<>|)\]}]*""", "[redacted home]"),
)


def redact(value, private_values=()):
    if isinstance(value, str):
        for pattern, replacement in REPLACEMENTS:
            value = re.sub(pattern, replacement, value)
        for private in private_values:
            value = value.replace(private, "[redacted]")
        return value
    if isinstance(value, list):
        return [redact(item, private_values) for item in value]
    if isinstance(value, dict):
        return {key: redact(item, private_values) for key, item in value.items()}
    return value
