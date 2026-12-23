import shutil
from datetime import date
from types import SimpleNamespace as NS

import cv2
import numpy as np
import pytest
from conftest import TAKE_ID
from fastapi.testclient import TestClient
from lineapp.main import create_app

from linecaller.core import court

PT = "baseline_far/doubles_left"


def with_pictures(client, cams=(0,)):
    img = np.zeros((720, 1280, 3), np.uint8)
    client.app.state.camera_monitor = NS(latest=lambda c: img if c in cams else None, close=lambda: None)
    return client


@pytest.fixture
def cal(client):
    """A client with today's picture of camera 0 taken."""
    assert with_pictures(client).post("/api/calibration/0/still").status_code == 200
    return client


def click(client, **kw):
    body = dict(kind="point", name=PT, u=100.0, v=200.0)
    body["frame"] = client.get("/api/calibration/0").json()["frame"]
    body.update(kw)
    return client.post("/api/calibration/0/click", json=body)


def test_click_get_delete(cal):
    assert click(cal).status_code == 200
    r = cal.get("/api/calibration/0").json()
    assert r["points"][0]["name"] == PT and PT in r["key_points"]
    r = cal.post("/api/calibration/0/delete", json={"kind": "point", "name": PT})
    assert r.status_code == 200 and r.json()["points"] == []


def test_edits_return_the_full_view(cal):
    """The page replaces its view with each edit's reply, so it needs the court geometry too."""
    full = set(cal.get("/api/calibration/0").json())
    for r in [
        click(cal),
        cal.post("/api/calibration/0/delete", json={"kind": "point", "name": PT}),
        cal.post("/api/calibration/0/still"),
    ]:
        assert r.status_code == 200 and set(r.json()) == full


def test_nothing_to_click_on_before_a_picture(client, paths):
    r = client.get("/api/calibration/0")
    assert r.status_code == 200 and r.json()["has_still"] is False
    assert client.get("/api/calibration/0/still").status_code == 404
    for r in [click(client), client.post("/api/calibration/0/fit"),
              client.post("/api/calibration/0/delete", json={"kind": "point", "name": PT})]:
        assert r.status_code == 422 and "take a picture" in r.json()["detail"]
    assert not (paths.calibration / date.today().isoformat()).exists()  # looking makes no calibration day


def test_picture_needs_a_streaming_camera(client):
    r = with_pictures(client, cams=()).post("/api/calibration/0/still")
    assert r.status_code == 503 and "not streaming" in r.json()["detail"]
    assert client.post("/api/calibration/9/still").status_code == 422


def test_a_new_picture_drops_the_old_clicks(cal):
    old = click(cal).json()["frame"]
    r = cal.post("/api/calibration/0/still").json()
    assert r["points"] == [] and r["frame"] != old
    assert click(cal, frame=old).status_code == 422
    got = cal.get("/api/calibration/0/still")
    assert got.headers["content-type"] == "image/png"
    assert cv2.imdecode(np.frombuffer(got.content, np.uint8), cv2.IMREAD_COLOR).shape == (720, 1280, 3)


def test_bad_point_422(cal):
    r = click(cal, name="nope")
    assert r.status_code == 422 and "unknown point nope" in r.json()["detail"]
    assert cal.get("/api/calibration/9").status_code == 422


def test_fit_and_overlay_go_to_today(cal, paths):
    assert cal.get("/api/calibration/0/overlay").status_code == 404
    n = 0
    for name, (x, z) in court.KEY_POINTS.items():
        u, v = 50 * x + 640, 50 * z + 360
        if 0 < u < 1280 and 0 < v < 720:
            assert click(cal, name=name, u=u, v=v).status_code == 200
            n += 1
    assert n >= 6
    r = cal.post("/api/calibration/0/fit")
    assert r.status_code == 200 and set(r.json()) == {"rms_px", "flags", "k1", "k2"}
    o = cal.get("/api/calibration/0/overlay")
    assert o.status_code == 200 and o.headers["content-type"] == "image/png"
    assert (paths.calibration / date.today().isoformat() / "cam0.json").exists()


def test_locked_during_run_409(paths):
    import threading

    gate = threading.Event()
    with TestClient(create_app(paths, speed=1.0, gate=(5, gate))) as c:
        with_pictures(c)
        c.put("/api/settings", json={"take": TAKE_ID})
        r = c.post("/api/runs", json={"source": "cache"})
        assert r.status_code == 201, r.text
        try:
            assert c.get("/api/calibration/0").status_code == 200
            assert click(c).status_code == 409
            assert c.post("/api/calibration/0/delete", json={"kind": "point", "name": PT}).status_code == 409
            assert c.post("/api/calibration/0/still").status_code == 409
            assert c.post("/api/calibration/0/fit").status_code == 409
        finally:
            c.post("/api/runs/current/stop")


def test_a_new_picture_makes_the_camera_uncalibrated(cal, paths):
    """It is taken because the camera moved: until the next fit, live calling must not use the old one."""
    day = paths.calibration / date.today().isoformat()
    for c in (0, 1):
        shutil.copy(paths.calibration / "2026-01-01" / f"cam{c}.json", day)
    cams = lambda: {c["id"]: (c["calibrated"], c["calib_day"]) for c in cal.get("/api/cameras").json()}  # noqa: E731
    assert cams()[0] == (True, day.name)
    assert cal.post("/api/calibration/0/still").json()["cal"] is None
    assert cams()[0] == (False, day.name) and cams()[1] == (True, day.name)
