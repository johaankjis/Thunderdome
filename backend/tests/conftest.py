import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "contracts" / "examples"


@pytest.fixture
def contract():
    schema = json.loads((ROOT / "contracts" / "api.schema.json").read_text())

    def validate(name, data):
        Draft202012Validator({**schema, "$ref": f"#/$defs/{name}"}).validate(data)
        text = json.dumps(data)
        for private in (
            "fake" + "@example.com", "/home/" + "fighter", "PRIVATE THINKING",
            "SAMPLE FILE CONTENTS", "SAMPLE-SESSION", "SAMPLE-THREAD",
        ):
            assert private not in text
        from thunderdome.grades import inventory
        from thunderdome.runners import EXPERIMENT

        assert all(name not in text for name in inventory(EXPERIMENT / "hidden"))
        return data

    return validate


@pytest.fixture(autouse=True)
def no_local_benchmarks(tmp_path_factory, monkeypatch):
    """The private benchmarks on this machine must not change what a test sees."""
    monkeypatch.setenv("TD_BENCHMARKS", str(tmp_path_factory.getbasetemp() / "no-benchmarks"))
