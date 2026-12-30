import json
import shutil

import pytest

from thunderdome import materials
from thunderdome.grades import inventory


def test_the_names_alone_give_the_same_digest_and_inventory(tmp_path):
    full, reduced = tmp_path / "full", tmp_path / "reduced"
    for target in (full, reduced):
        shutil.copytree(materials.EXPERIMENT / "fixture", target / "fixture", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(materials.EXPERIMENT / "BUG.md", target)
    shutil.copytree(materials.EXPERIMENT / "hidden", full / "hidden")
    with pytest.raises(RuntimeError):
        materials.materials_sha256(reduced)
    (reduced / "hidden.json").write_text(json.dumps(materials.summary()))
    assert materials.hidden_tests(reduced) == inventory(full / "hidden") == materials.hidden_tests()
    assert materials.materials_sha256(reduced) == materials.materials_sha256(full) == materials.materials_sha256()
    text = (reduced / "hidden.json").read_text()
    assert "assert" not in text and "import" not in text
    test = next((full / "hidden").glob("test_*.py"))
    test.write_text(test.read_text() + "\n# changed\n")
    assert materials.materials_sha256(full) != materials.materials_sha256(reduced)
