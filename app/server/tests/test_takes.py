import json

from conftest import TAKE_ID, VIDEOS


def make_take(paths, take_id, **files):
    d = paths.recordings / take_id
    d.mkdir(parents=True)
    for name, text in files.items():
        (d / name).write_text(text)
    return d


def test_takes_lists_newest_first_and_skips_excluded(client, paths):
    make_take(paths, "2026-01-01/11-00-00")
    make_take(paths, "2026-02-01/09-00-00")
    make_take(paths, "2026-02-01/12-00-00", **{"take.json": json.dumps({"excluded": True})})
    r = client.get("/api/takes")
    assert r.status_code == 200
    assert [t["id"] for t in r.json()] == ["2026-02-01/09-00-00", "2026-01-01/11-00-00", TAKE_ID]


def test_takes_reports_has_detections(client, paths):
    make_take(paths, "2026-02-01/09-00-00")
    by_id = {t["id"]: t for t in client.get("/api/takes").json()}
    assert by_id[TAKE_ID]["has_detections"] is True
    assert by_id[TAKE_ID]["cameras"] == [0, 1]
    assert by_id[TAKE_ID]["mode"] == "singles"
    assert by_id[TAKE_ID]["duration_s"] > 0
    empty = by_id["2026-02-01/09-00-00"]
    assert empty["has_detections"] is False and empty["cameras"] == [] and empty["duration_s"] is None


def test_takes_lists_invalid_take_json_with_error(client, paths):
    (paths.recordings / TAKE_ID / "take.json").write_text("{bad")
    (t,) = client.get("/api/takes").json()
    assert t["id"] == TAKE_ID and t["error"]
    assert t["cameras"] == [0, 1] and t["has_detections"] is True


def test_delete_take_moves_it_to_trash(client, paths):
    make_take(paths, "2026-02-01/09-00-00", **{"note.txt": "x"})
    r = client.delete("/api/takes/2026-02-01/09-00-00")
    assert r.status_code == 200
    assert not (paths.recordings / "2026-02-01/09-00-00").exists()
    assert (paths.recordings.parent / "deleted-takes" / "2026-02-01/09-00-00" / "note.txt").read_text() == "x"
    assert not (paths.recordings / ".trash").exists()  # nothing scanning recordings/ may find a deleted take
    assert [t["id"] for t in client.get("/api/takes").json()] == [TAKE_ID]


def test_delete_unknown_take_404(client):
    assert client.delete("/api/takes/2026-03-03/01-02-03").status_code == 404
    assert client.delete("/api/takes/not-a-take").status_code == 404


def test_delete_selected_take_clears_the_setting(client, paths):
    assert client.put("/api/settings", json={"take": TAKE_ID}).status_code == 200
    assert client.delete(f"/api/takes/{TAKE_ID}").status_code == 200
    assert client.get("/api/settings").json()["take"] is None


def test_delete_take_refused_during_run_409(paths):
    import threading

    from fastapi.testclient import TestClient
    from lineapp.main import create_app

    gate = threading.Event()
    with TestClient(create_app(paths, gate=(5, gate))) as c:
        c.put("/api/settings", json={"take": TAKE_ID})
        assert c.post("/api/runs", json={"source": "cache"}).status_code == 201
        assert c.delete(f"/api/takes/{TAKE_ID}").status_code == 409
        c.post("/api/runs/current/stop")
    assert (paths.recordings / TAKE_ID).is_dir()


def test_trash_moves_across_filesystems(paths, monkeypatch):
    """recordings/ may be a mount on a data disk: a plain rename then fails with EXDEV."""
    import errno
    import os

    from lineapp import takes

    def no_rename(src, dst, *a, **kw):
        raise OSError(errno.EXDEV, "Invalid cross-device link")

    monkeypatch.setattr(os, "rename", no_rename)
    dst = takes.trash(paths, TAKE_ID)
    assert dst.is_dir() and not (paths.recordings / TAKE_ID).exists()
