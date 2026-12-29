from difflib import unified_diff
from time import perf_counter

import pytest

from thunderdome.commands import blocked_address
from thunderdome.patches import line_counts, parse_patch
from thunderdome.redaction import redact, redact_patch


def patch(old_path, new_path, old, new):
    return "\n".join(unified_diff(old, new, f"a/{old_path}", f"b/{new_path}", lineterm="")) + "\n"


def assert_patch_structure(original, sanitized):
    before, after = parse_patch(original), parse_patch(sanitized)
    assert line_counts(before) == line_counts(after)
    assert len(before) == len(after)
    assert original.count("\n") == sanitized.count("\n")
    for left, right in zip(before, after, strict=True):
        assert (left.old, left.new, left.unsupported) == (right.old, right.new, right.unsupported)
        for old_hunk, new_hunk in zip(left.hunks, right.hunks, strict=True):
            assert old_hunk[:2] == new_hunk[:2]
            assert [line[0] for line in old_hunk[2]] == [line[0] for line in new_hunk[2]]


@pytest.mark.parametrize("option", [
    "-u{}", "-u {}", "--user={}", "--user {}", "-U{}", "--proxy-user={}", "--proxy-user {}",
    "'-u{}'", "--user '{}'","-u\"{}\"", "--proxy-user='{}'", '--user "alpha:"{}',
])
def test_curl_userinfo_is_redacted(option):
    secret = "fictional" + "-credential"
    value = "alpha:" + secret
    assert secret not in redact("curl " + option.format(value) + " https://example.org")


@pytest.mark.parametrize("userinfo", [
    "alpha:p%40ss", "alpha:seg@ment@%40", "alpha:%FF%40&=+—(", "alpha:seg/ment?frag#",
])
def test_url_userinfo_is_redacted_as_one_span(userinfo):
    assert redact("https://" + userinfo + "@example.org/path") == "https://[redacted]@example.org/path"


def test_email_in_quoted_code_is_redacted():
    address = "case.work+" + "tag@" + "example.org"
    raw = patch("message.py", "message.py", [], [f'message = "{address}"'])
    assert address not in redact_patch(raw)


def test_no_git_headers_and_mode_for_each_side_of_rename():
    secret = "some" + "-value"
    python = patch("auth.py", "auth.py", ["before()"], ["password = getpass()"])
    yaml = patch("settings.yml", "settings.yml", [], ["password: " + secret])
    renamed = patch("auth.py", "auth.txt", [
        "def f(token: str) -> str:",
        "    password = getpass()",
        "    return token",
    ], ["password: " + secret])
    original = python + yaml + renamed
    sanitized = redact_patch(original)
    assert secret not in sanitized
    assert "-def f(token: str) -> str:" in sanitized
    assert "-    password = getpass()" in sanitized
    assert_patch_structure(original, sanitized)


def test_git_rename_and_output_path_modes():
    secret = "fictional" + "-value"
    original = ("diff --git a/file.py b/file.txt\nsimilarity index 50%\n"
                "rename from file.py\nrename to file.txt\n") + patch(
        "file.py", "file.txt", ["password = getpass()", 'secret = "' + secret + '"'],
        ["secret: " + secret],
    )
    sanitized = redact_patch(original)
    assert secret not in sanitized
    assert "-password = getpass()" in sanitized
    assert_patch_structure(original, sanitized)
    assert parse_patch(sanitized)[0].unsupported


def test_multiline_private_key_keeps_every_patch_line():
    key = [
        "-----BEGIN " + "OPENSSH PRIVATE KEY-----",
        "first" + "-key-part",
        "second" + "-key-part",
        "-----END " + "OPENSSH PRIVATE KEY-----",
    ]
    old = ['data = """', *key, '"""', "old()"]
    new = ['data = """', *key, '"""', "new()"]
    original = patch("data.py", "data.py", old, new)
    sanitized = redact_patch(original)
    assert_patch_structure(original, sanitized)
    assert all(part not in sanitized for part in key)
    assert "+new()" in sanitized


def test_exact_multiline_value_keeps_every_patch_line():
    private = "nonpublic-" + "first\nnonpublic-" + "second"
    raw = patch("notes.txt", "notes.txt", private.splitlines(), ["new"])
    cleaned = redact_patch(raw, [private])
    assert "nonpublic-" not in cleaned
    assert_patch_structure(raw, cleaned)


@pytest.mark.parametrize("line", [
    'password = "{secret}"',
    "password = '{secret}'",
    "password = `{secret}`",
    'password = "first\\\"{secret}"',
    "password = 'first\\'{secret}'",
    "password = `first\\`{secret}\nsecond`",
    'password = """first\\n\n{secret}\nlast"""',
    "password = '''\n{secret}\n'''",
    'password = r"""first\n{secret}"""',
    '# password: {secret}',
    '// password: {secret}',
    '"""Developer note.\npassword: {secret}\n"""',
    'settings = {{"password": "{secret}"}}',
])
def test_program_literal_forms(line):
    secret = "fixture" + "-credential"
    raw = patch("module.py", "module.py", [], line.format(secret=secret).splitlines())
    sanitized = redact_patch(raw)
    assert secret not in sanitized
    assert_patch_structure(raw, sanitized)


def test_new_and_old_contexts_are_both_redacted():
    secret = "fictional" + "-sample"
    raw = patch("module.py", "module.yaml",
                ["password: " + secret, "old = getpass()"], ["password: " + secret, "new: example"])
    sanitized = redact_patch(raw)
    assert " password: [redacted]" in sanitized
    assert secret not in sanitized
    assert_patch_structure(raw, sanitized)


def test_yaml_literal_block():
    secret = "private" + "-example"
    raw = patch("settings.yaml", "settings.yaml", [], [" password: |", "   " + secret, " next: sample"])
    sanitized = redact_patch(raw)
    assert secret not in sanitized
    assert "+ next: sample" in sanitized
    assert_patch_structure(raw, sanitized)


def test_private_path_keeps_source_line_classification():
    path = "hidden-folder/test_" + "content.py"
    raw = patch(path, path, ["old"], ["new"])
    sanitized = redact_patch(raw, [path])
    assert path not in sanitized
    assert line_counts(parse_patch(sanitized)) == line_counts(parse_patch(raw))


def test_program_signatures_calls_empty_strings_and_decorators_survive():
    raw = patch("module.py", "module.py", [], [
        "def f(token: str) -> str: return token",
        "tokens = text.split()",
        "password = getpass()",
        'secret = ""',
        "@pytest.mark.parametrize(",
        '    "token", ["test input"],',
        ")",
    ])
    assert redact_patch(raw) == raw


@pytest.mark.parametrize(("unit", "scan"), [
    ("a.", redact),
    ("a-", redact),
    ("<<X ", blocked_address),
    ("x\n<<X ", blocked_address),
    ('"a ' + "\\" + '"', redact),
    ("'a " + "\\" + "'", blocked_address),
    ("://", redact),
    ("://:" + "a" * 15, redact),
])
def test_hostile_text_scans_scale_linearly(unit, scan):
    small = unit * (50_000 // len(unit))
    large = small * 4

    def measure(value):
        start = perf_counter()
        scan(value)
        return perf_counter() - start

    # Compare minimums to reduce noise from unrelated scheduling pauses.
    short = min(measure(small) for _ in range(3))
    long = min(measure(large) for _ in range(3))
    assert long < max(8 * short, 0.30)
    assert long < 0.85


def test_annotated_program_assignment_redacts_only_literal():
    secret = "fictional" + "-credential"
    raw = patch("module.py", "module.py", [], [
        "token: str | None = '" + secret + "'",
        "password: str = getpass()",
    ])
    sanitized = redact_patch(raw)
    assert secret not in sanitized
    assert "+password: str = getpass()" in sanitized
    assert_patch_structure(raw, sanitized)


def test_overlapping_private_values_are_redacted_together():
    first, shared, last = "private-" + "first", "_shared_", "private-" + "last"
    assert redact(first + shared + last, (first + shared, shared + last)) == "[redacted]"


BASIC = "ZGVtbzpwbGFjZWhvbGRlcg" + "=="


@pytest.mark.parametrize("text,secret", [
    ("curl -H 'Authorization: Basic %s' https://example.org/x" % BASIC, BASIC),
    ('{"Authorization": "Basic %s"}' % BASIC, BASIC),
    ("login with Basic %s now" % BASIC, BASIC),
    ("curl -H 'Authorization: rawdemovalue'", "rawdemovalue"),
    ("curl -H 'Cookie: session=demovalue; other=demotwo'", "demo"),
    ("wget --password DEMO-PASSWORD https://example.org/x", "DEMO-PASSWORD"),
    ("wget --http-password='demo value' x", "demo value"),
    ("tool --api-key demovalue run", "demovalue"),
    ("curl --oauth2-bearer demovalue x", "demovalue"),
    ("curl --oauth2-bearer=demovalue x", "demovalue"),
    ("sshpass -p demovalue ssh host", "demovalue"),
    ("sshpass -pdemovalue ssh host", "demovalue"),
    ("curl https://demo:pa/ss@example.org/x", "pa/ss"),
    ("curl https://demo:p@ss/word@example.org/x", "word"),
])
@pytest.mark.parametrize("code", [False, True])
def test_logins_in_headers_and_options(text, secret, code):
    clean = redact(text, code=code)
    # In source, a plain word after a space is probably prose, and so is one after "authorization:".
    prose = code and (secret == "rawdemovalue" or "--api-key demo" in text)
    assert (secret in clean) == prose
    assert redact(clean, code=code) == clean


@pytest.mark.parametrize("text", [
    "https://example.invalid/teams/@ops", "https://example.invalid:8080/@scope/package", "http://[::1]/@x",
    'tokenizer = "word"', 'secretary = "Ann"', "Basic functionality works", "# Basic tests",
    'parser.add_argument("--password", help="the login")', "authorization = request.headers.get(name)",
    "authorization: str | None = None", "cookie: string", "# use --password to sign in",
])
def test_ordinary_source_is_left_alone(text):
    assert redact(text, code=True) == text


@pytest.mark.parametrize("text,expected", [
    ('ARGS = ["--token=DEMO123", "--quiet"]\nkeep = "this"', 'ARGS = ["--token=[redacted]", "--quiet"]\nkeep = "this"'),
    ("ARGS = ['--password=DEMO 123', '--quiet']\nkeep()", "ARGS = ['--password=[redacted]', '--quiet']\nkeep()"),
    ('run("curl --token DEMO123")\nkeep("this")', 'run("curl --token [redacted]")\nkeep("this")'),
    ('run("curl --token=DEMO123", "x y")\nkeep()', 'run("curl --token=[redacted]", "x y")\nkeep()'),
    ('run("curl -u demo:DEMO123", "x y")\nkeep()', 'run("curl -u [redacted]", "x y")\nkeep()'),
    ('run(["--user=demo:DEMO 123", "x y"])\nkeep()', 'run(["--user=[redacted]", "x y"])\nkeep()'),
    ('run("sshpass -p DEMO123", "x y")\nkeep()', 'run("sshpass -p [redacted]", "x y")\nkeep()'),
    ('x = "{\\"--token=DEMO 123\\", \\"y z\\"}"\nkeep()', 'x = "{\\"--token=[redacted]\\", \\"y z\\"}"\nkeep()'),
])
@pytest.mark.parametrize("code", [False, True])
def test_quoted_options_end_at_their_own_quote(text, expected, code):
    assert redact(text, code=code) == expected
    assert redact(expected, code=code) == expected


@pytest.mark.parametrize("text,expected", [
    ('wget "--password=DEMO 123" https://example.org/x', 'wget "--password=[redacted]" https://example.org/x'),
    ("wget '--password=DEMO'\\''123' https://example.org/x", "wget '--password=[redacted] https://example.org/x"),
])
def test_quoted_shell_options(text, expected):
    assert redact(text) == expected


def test_a_quoted_option_keeps_the_rest_of_the_patch():
    patch = ("diff --git a/src/run.py b/src/run.py\n--- a/src/run.py\n+++ b/src/run.py\n@@ -1 +1,3 @@\n"
             '-old = "value"\n+ARGS = ["--token=DEMO123", "--quiet"]\n+LABEL = "kept"\n+print(LABEL)\n')
    assert redact_patch(patch) == patch.replace("DEMO123", "[redacted]")


def test_header_and_option_scans_are_linear():
    for piece in ('"--token a ', "'--token=a", '\\"--token=', '"--token=a" ', "`--a'\"", "-u a:b' ",
                  "--token", "a.", "Basic ", "cookie:", "authorization:", "--a ", "https://a:b/"):
        start = perf_counter()
        redact(piece * (200_000 // len(piece)))
        assert perf_counter() - start < 2, piece
