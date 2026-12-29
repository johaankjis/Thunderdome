import importlib.util
import os

from thunderdome.exports import ExportWorker
from thunderdome.live import LiveController
from thunderdome.storage import Database, database_path

from .conftest import ROOT


def test_preview_reads_a_copy_and_starts_nothing(tmp_path, monkeypatch):
    path = tmp_path / "fights.sqlite"
    monkeypatch.setenv("TD_DB", str(path))
    monkeypatch.setenv("TD_BOX_GATEWAY", "http://127.0.0.1:9/box")
    monkeypatch.setenv("TD_OWNER_TOKEN", "x" * 40)
    database = Database(database_path())
    database.initialize()
    before = path.read_bytes()

    def refuse(*_args):
        raise AssertionError("The preview must not start anything")
    for owner, name in ((ExportWorker, "start"), (ExportWorker, "tick"), (LiveController, "initialize")):
        monkeypatch.setattr(owner, name, refuse)
    spec = importlib.util.spec_from_file_location("make_preview", ROOT / "scripts" / "dev" / "make-preview.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    saved_environment = dict(os.environ)
    try:
        assert module.collect(path)["/api/fights"] == {"fights": []}
    finally:
        os.environ.clear()
        os.environ.update(saved_environment)
    assert path.read_bytes() == before
