"""Synthetic logins only. Every value here is made up."""
import base64
import json
from time import perf_counter

import pytest

from thunderdome.log_events import claude_events, codex_events
from thunderdome.patches import parse_patch
from thunderdome.publication import (
    MAX_PATCH, PROJECT_PATHS, PROGRAMS, has_credential, private_text, programs, public_data, public_patch, safe_to_publish, scan,
)
from thunderdome.runners import RecordedRun, import_recording
from thunderdome.storage import Database, event, public_event

from .conftest import EXAMPLES, ROOT

SECRET = "opaque-made-up-value-999"
LOGIN = json.dumps({"refresh_" + "token": SECRET})
CLAUDE = "sk-" + "ant-" + "x" * 20
FIX = (EXAMPLES / "run-standin/patch-a.diff").read_bytes()


def nested(text, depth):
    for _ in range(depth):
        text = json.dumps({"output": text})
    return text


@pytest.mark.parametrize("depth", range(12))
def test_a_login_is_found_however_deep_the_json_is_nested(depth):
    assert has_credential(nested(LOGIN, depth))
    assert has_credential(nested(CLAUDE, depth))


@pytest.mark.parametrize("encoded", [
    base64.b64encode(LOGIN.encode()),
    b"prefix" + base64.b64encode(LOGIN.encode()),
    base64.b64encode(base64.b64encode(LOGIN.encode())),
    base64.urlsafe_b64encode(CLAUDE.encode()),
    json.dumps(base64.encodebytes((LOGIN * 4).encode()).decode()).encode(),
    LOGIN.encode().hex().encode(),
    LOGIN.encode("utf-16"),
    LOGIN.replace('"', "%22").encode(),
    LOGIN.replace('"', "%2522").encode(),
    LOGIN.replace('"', "&quot;").encode(),
    LOGIN.replace('"', "\\u0022").encode(),
    LOGIN.replace('"', "\\x22").encode(),
    LOGIN.replace("refresh", "re\u200bfresh").encode(),
    LOGIN.replace("_", "\\u005f").encode(),
    b"-----BEGIN " + b"OPENSSH PRIVATE KEY-----",
    b"'refresh_" + b"token' = 1",
    b'\xff\xfe{"access_' + b'token"  : broken',
    b"%25" + b"25" * 20 + b"22",  # Nobody honest quotes this often, so it counts as found.
])
def test_encoded_and_malformed_logins_are_found(encoded):
    assert has_credential(encoded)


@pytest.mark.parametrize("text", [
    '{"input_tokens": 5, "output_tokens": 9}', "valid_token = value", "tests/test_split.py", "5 passed in 0.01s",
    "The people argument must be at least 1.", "", base64.b64encode(bytes(range(256)) * 40).decode(),
])
def test_ordinary_output_is_not_a_login(text):
    assert not has_credential(text)


@pytest.mark.parametrize("piece", [
    "\\", "QUJDREVG", "eyJ", "41", '{\\"a\\": \\"b\\"},', "%25", "hello ", "--token=$", "a@", "://a", '"', "'", "sshpass -p '", "a b\n",
])
def test_crafted_input_is_checked_in_bounded_time(piece):
    text = "z" + piece * (MAX_PATCH // len(piece) - 1)
    begun = perf_counter()
    has_credential(text)
    safe_to_publish(text)
    assert perf_counter() - begun < 8  # It takes under one second. Quadratic work would take hours.


def test_scan_finds_a_login_across_the_edge_of_a_block(tmp_path):
    path = tmp_path / "stderr-a.txt"
    path.write_bytes(b" " * (1024 * 1024 - 10) + CLAUDE.encode() + b" " * 5000)
    assert scan([path])
    path.write_bytes(b" " * 3_000_000)
    assert not scan([path])


# What the last review used to break the text cleaner, and more.
COMMANDS = [
    f"""sh -c 'id "-u" "fighter" && curl --user {SECRET} example.com'""",
    f"""sh -c 'foo "--token={SECRET}" "--other" && echo ok'""",
    f"""# It's testing ["--token={SECRET}", "--quiet"] -- don't skip!""",
    f'--token=" {SECRET}', f"sshpass -p 'unclosed\n sshpass -p {SECRET}", f"echo '{SECRET}", f'echo "$(echo {SECRET}',
    f"{SECRET}", f"./{SECRET}/run", f"env X={SECRET} pytest", f"cat <<{SECRET}\n{SECRET}\n{SECRET}",
    f"python3 -c 'print(\"{SECRET}\")'", nested(LOGIN, 3), f"git commit -m {SECRET}", "\x00" + SECRET,
]


@pytest.mark.parametrize("command", COMMANDS)
def test_no_part_of_a_command_or_message_is_ever_public(command):
    codex = [{"type": "item.completed", "item": item} for item in (
        {"id": "1", "type": "command_execution", "command": command, "aggregated_output": command, "exit_code": 0},
        {"id": "2", "type": "agent_message", "text": command},
        {"id": "3", "type": "file_change", "changes": [{"path": command}, {"path": "/srv/td/fight/project/tabsplit/split.py"}]},
    )]
    claude = [{"type": "assistant", "message": {"content": [
        {"type": "text", "text": command},
        {"type": "tool_use", "id": "1", "name": "Bash", "input": {"command": command}},
        {"type": "tool_use", "id": "2", "name": "Grep", "input": {"path": command, "pattern": command}},
        {"type": "tool_use", "id": "3", "name": "Write", "input": {"file_path": command, "content": command}},
    ]}}]
    steps = [*codex_events(codex, "b", "/srv/td/fight/project"), *claude_events(claude, "a", "/srv/td/fight/project", None, None, None)]
    assert len(steps) == 7 and SECRET in json.dumps(steps)  # The private steps keep everything.
    public = [public_event(step) for step in steps]
    text = json.dumps([{key: entry[key] for key in ("type", "data", "text")} for entry in public])
    assert SECRET not in text and "sshpass" not in text and "\\u0000" not in text
    assert public[2]["data"] == {"paths": ["tabsplit/split.py"], "other_files": 1}


@pytest.mark.parametrize(("command", "names"), [
    ("bash -lc 'pytest -q | tail -3'", ["pytest", "tail"]), ("python -m pytest tests", ["python", "pytest"]),
    ("/usr/bin/git status", ["git"]), ("my-own-name --x", ["other"]), ("", ["other"]), ("x" * 100_000, ["other"]),
])
def test_only_known_program_names_are_public(command, names):
    assert programs(command) == names
    assert set(names) <= PROGRAMS | {"other"}


def test_public_data_is_an_allowlist():
    entry = event("command", {"command": "ls " + SECRET, "exit_code": 0, "output": SECRET}, "a")
    assert entry["data"] == {"programs": ["ls"], "exit_code": 0}
    assert public_data("command", entry["data"]) == entry["data"]
    with pytest.raises(ValueError):
        event("thinking", {"text": SECRET})
    with pytest.raises(ValueError):
        event("finished", {"time_ms": SECRET, "exit_code": 0})
    assert "@" not in event("foul", {"code": "test_deleted", "evidence": "by someone@" + "example.org"})["text"]


def test_the_public_paths_are_those_of_the_original_project():
    fixture = ROOT / "scripts/experiments/0b3/fixture"
    paths = {path.relative_to(fixture).as_posix() for path in fixture.rglob("*")
             if "__pycache__" not in path.parts and ".pytest_cache" not in path.parts}
    assert paths | {"."} == PROJECT_PATHS


def test_an_ordinary_patch_is_published_to_the_byte():
    assert public_patch(FIX) == (FIX.decode(), "published")
    assert public_patch(b"") == public_patch(None) == (None, "none")


@pytest.mark.parametrize("line", [
    b"# Fix --token=\" handling when a quote is missing", b"# sshpass -p 'unclosed", b"x = " + json.dumps(LOGIN).encode(),
    b"password = 'hunter2'", b"# by someone@" + b"example.org", b"open('/home/" + b"someone/x')", b"x = '" + b"a1" * 10 + b"'",
    b"x = '\\x61\\x62'", b"x = \xff\xfe", b"x = 1  # \xe2\x80\xae hidden", b"import base64", b"x = 1\r", b"x = 4111111111111111",
    b"open('/etc/" + b"passwd')", b"# test_exact_shares", b"x = '%61ccess_%74oken'", b"# " + base64.b64encode(LOGIN.encode()),
])
def test_a_doubtful_patch_is_withheld_and_never_altered(line):
    patch = FIX + b"diff --git a/note.py b/note.py\nnew file mode 100644\n--- /dev/null\n+++ b/note.py\n@@ -0,0 +1 @@\n+" + line + b"\n"
    assert public_patch(patch, {"test_exact_shares"}) == (None, "withheld")


@pytest.mark.parametrize("patch", [FIX * 2000, FIX.replace(b"a/tabsplit/split.py b/", b'"a/caf\\303\\251.py" "b/'), b"\x00" + FIX])
def test_a_large_or_odd_patch_is_withheld(patch):
    assert public_patch(patch) == (None, "withheld")


def test_private_text_of_the_owner():
    assert private_text("write to someone@" + "example.org") and private_text("see /home/" + "someone") and private_text(LOGIN)
    assert private_text("https://name:word@" + "example.org/x") and private_text(None)
    assert not private_text("The password reset loses a cent. See @pytest.mark.skip.")


def recording(tmp_path, name="unsafe"):
    import shutil
    folder = tmp_path / name
    shutil.copytree(EXAMPLES / "run-standin", folder)
    return folder


@pytest.mark.parametrize("name", ["stderr-a.txt", "patch-b.diff", "models-b.json", "events-a.jsonl", "version-a.txt", "tests-b.txt"])
def test_an_unsafe_recording_publishes_nothing_of_the_fight(tmp_path, contract, name):
    folder = recording(tmp_path)
    with (folder / name).open("a") as target:
        target.write("\n" + nested(LOGIN, 4) + "\n")
    runner = RecordedRun(folder)
    database = Database(tmp_path / "db.sqlite")
    database.initialize()
    assert import_recording(database, runner, runner.fight_id)
    with database.transaction() as db:
        fight, events = contract("Fight", database.fight(db, runner.fight_id)), database.events(db, runner.fight_id)
    assert fight["no_contest_code"] == "unsafe_output"
    assert {entry["type"] for entry in events} <= {"fight_start", "finished", "no_contest"}
    assert all(corner["patch"] is None and not corner["fouls"] for corner in fight["corners"].values())


def test_a_withheld_patch_is_still_graded_and_its_original_is_kept(tmp_path, contract):
    folder = recording(tmp_path, "withheld")
    path = folder / "patch-a.diff"
    odd = path.read_bytes() + b"diff --git a/build/n.txt b/build/n.txt\nnew file mode 100644\n--- /dev/null\n+++ b/build/n.txt\n@@ -0,0 +1 @@\n+password\n"
    path.write_bytes(odd)
    fight, _ = RecordedRun(folder).run("f_withheld")
    corner = contract("Corner", fight["corners"]["a"])
    assert (corner["patch"], corner["patch_status"], corner["grade"]["valid"], corner["lines_changed"]) == (None, "withheld", True, 4)
    assert path.read_bytes() == odd and parse_patch(odd.decode())
