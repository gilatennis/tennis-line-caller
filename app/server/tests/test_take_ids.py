import json

import pytest

from conftest import TAKE_ID
from lineapp import takes


@pytest.mark.parametrize("bad", ["../../etc", "2026-01-01", "2026-01-01/99-99-99", "../2026-01-01/10-00-00"])
def test_resolve_rejects(paths, bad):
    with pytest.raises(takes.TakeNotFound):
        takes.resolve(paths, bad)


def test_resolve_rejects_excluded(paths):
    (paths.recordings / TAKE_ID / "take.json").write_text(json.dumps({"excluded": True}))
    with pytest.raises(takes.TakeNotFound):
        takes.resolve(paths, TAKE_ID)


def test_resolve_accepts_fixture_take(paths):
    assert takes.resolve(paths, TAKE_ID) == paths.recordings / TAKE_ID
    assert takes.calib_dir(paths, TAKE_ID) == paths.calibration / "2026-01-01"


def test_list_takes(paths):
    assert [t["id"] for t in takes.list_takes(paths)] == [TAKE_ID]
    (paths.recordings / TAKE_ID / "take.json").write_text("{bad")
    (t,) = takes.list_takes(paths)
    assert t["id"] == TAKE_ID and t["error"]
