import shutil

import pytest
from conftest import TAKE_ID
from fastapi.testclient import TestClient
from lineapp.main import create_app

from linecaller.core import court

PT = "baseline_far/doubles_left"


def click(client, **kw):
    body = dict(kind="point", name=PT, u=100.0, v=200.0, frame=0)
    body.update(kw)
    return client.post("/api/calibration/0/click", params={"take": TAKE_ID}, json=body)


def test_calibration_api_click_get_delete(client):
    assert click(client).status_code == 200
    r = client.get("/api/calibration/0", params={"take": TAKE_ID}).json()
    assert r["points"][0]["name"] == PT and PT in r["key_points"]
    r = client.post("/api/calibration/0/delete", params={"take": TAKE_ID}, json={"kind": "point", "name": PT})
    assert r.status_code == 200 and r.json()["points"] == []


def test_calibration_edits_return_the_full_view(client):
    """The page replaces its view with each edit's reply, so it needs the court geometry too."""
    full = set(client.get("/api/calibration/0", params={"take": TAKE_ID}).json())
    edits = [
        click(client),
        client.post("/api/calibration/0/delete", params={"take": TAKE_ID}, json={"kind": "point", "name": PT}),
        client.post("/api/calibration/0/frame", params={"take": TAKE_ID}, json={"frame": 0}),
    ]
    for r in edits:
        assert r.status_code == 200 and set(r.json()) == full


def test_calibration_clicks_shared_by_takes_of_one_date(client, paths):
    other = paths.recordings / "2026-01-01" / "11-00-00"
    shutil.copytree(paths.recordings / TAKE_ID, other)
    click(client)
    r = client.get("/api/calibration/0", params={"take": "2026-01-01/11-00-00"}).json()
    assert len(r["points"]) == 1


def test_calibration_api_bad_point_422(client):
    r = click(client, name="nope")
    assert r.status_code == 422 and "unknown point nope" in r.json()["detail"]
    assert click(client, frame=9).status_code == 422
    assert client.get("/api/calibration/9", params={"take": TAKE_ID}).status_code == 422


def test_calibration_take_defaults_and_404(client):
    assert client.get("/api/calibration/0").status_code == 422
    assert client.get("/api/calibration/0", params={"take": "2026-01-01/99-99-99"}).status_code == 404
    client.put("/api/settings", json={"take": TAKE_ID})
    assert client.get("/api/calibration/0").status_code == 200


def test_calibration_fit_and_overlay(client, paths):
    cal = paths.calibration / "2026-01-01"
    assert client.get("/api/calibration/0/overlay", params={"take": TAKE_ID}).status_code == 404
    n = 0
    for name, (x, z) in court.KEY_POINTS.items():
        u, v = 50 * x + 640, 50 * z + 360
        if 0 < u < 1280 and 0 < v < 720:
            assert click(client, name=name, u=u, v=v).status_code == 200
            n += 1
    assert n >= 6
    r = client.post("/api/calibration/0/fit", params={"take": TAKE_ID})
    assert r.status_code == 200 and set(r.json()) == {"rms_px", "flags", "k1", "k2"}
    o = client.get("/api/calibration/0/overlay", params={"take": TAKE_ID})
    assert o.status_code == 200 and o.headers["content-type"] == "image/png"
    assert (cal / "overlay_cam0.png").exists()


def test_calibration_api_locked_during_run_409(paths):
    import threading

    gate = threading.Event()
    with TestClient(create_app(paths, speed=1.0, gate=(5, gate))) as c:
        c.put("/api/settings", json={"take": TAKE_ID})
        r = c.post("/api/runs", json={"source": "cache"})
        assert r.status_code in (200, 201), r.text
        try:
            assert c.get("/api/calibration/0", params={"take": TAKE_ID}).status_code == 200
            assert click(c).status_code == 409
            assert (
                c.post(
                    "/api/calibration/0/delete", params={"take": TAKE_ID}, json={"kind": "point", "name": PT}
                ).status_code
                == 409
            )
            assert c.post("/api/calibration/0/frame", params={"take": TAKE_ID}, json={"frame": 3}).status_code == 409
            assert c.post("/api/calibration/0/fit", params={"take": TAKE_ID}).status_code == 409
        finally:
            c.post("/api/runs/current/stop")


def test_calibration_fit_camera_without_video_422(client):
    # camera 2 is in the rig but the take has no video for it
    r = client.post("/api/calibration/2/fit", params={"take": TAKE_ID})
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == f"camera 2 has no video in {TAKE_ID}"
