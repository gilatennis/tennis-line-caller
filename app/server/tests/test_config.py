from lineapp.config import Paths

from linecaller.paths import REPO_ROOT


def test_rig_file_override(monkeypatch):
    monkeypatch.setenv("LINEAPP_RIG_FILE", "cameras.fake.json")
    assert Paths.default().rig_file == REPO_ROOT / "cameras.fake.json"


def test_rig_file_default(monkeypatch):
    monkeypatch.delenv("LINEAPP_RIG_FILE", raising=False)
    assert Paths.default().rig_file == REPO_ROOT / "cameras.json"
