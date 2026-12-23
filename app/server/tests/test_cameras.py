import json
import shutil
from datetime import date
from types import SimpleNamespace as NS

import cv2
import numpy as np
from conftest import TAKE_ID
from fastapi.testclient import TestClient
from lineapp.deps import get_discovery
from lineapp.main import create_app

POSITIONS = ["BASELINE_NEAR", "NET_NEAR_LEFT", "NET_NEAR_RIGHT", "BASELINE_FAR", "NET_FAR_LEFT", "NET_FAR_RIGHT"]


def by_id(rows):
    return {r["id"]: r for r in rows}


def test_cameras_listed_from_rig_positions(client, paths):
    rows = client.get("/api/cameras", params={"take": TAKE_ID}).json()
    assert len(rows) == 6
    got = by_id(rows)
    assert got[0]["position"] == "BASELINE_NEAR" and got[0]["half"] == "near"
    assert got[0]["has_video"] and got[0]["calibrated"] and got[0]["fps"] == 30.0
    assert got[0]["rms_px"] is not None

    rig = json.loads(paths.rig_file.read_text())
    for c in rig["cameras"]:
        c["id"] = (c["id"] + 3) % 6 + 10
    paths.rig_file.write_text(json.dumps(rig))
    rows2 = client.get("/api/cameras", params={"take": TAKE_ID}).json()
    assert sorted(r["position"] for r in rows2) == sorted(r["position"] for r in rows)


def test_camera_without_video_is_listed_offline(client):
    got = by_id(client.get("/api/cameras", params={"take": TAKE_ID}).json())
    assert got[2]["has_video"] is False and got[2]["fps"] is None
    assert got[2]["calibrated"] is False and got[2]["rms_px"] is None
    assert client.get("/api/cameras/2/frame", params={"take": TAKE_ID}).status_code == 404


def test_without_a_take_lists_the_calibration_live_calling_uses(client, paths):
    client.put("/api/settings", json={"take": TAKE_ID})  # an open take does not matter here
    got = by_id(client.get("/api/cameras").json())
    assert got[0]["has_video"] is False and got[0]["calibrated"] and got[0]["calib_day"] == "2026-01-01"
    assert got[3]["half"] == "far" and not got[3]["calibrated"]
    assert got[3]["calib_day"] == date.today().isoformat()
    (paths.calibration / "2999-01-01").mkdir()
    shutil.copy(paths.calibration / "2026-01-01" / "cam0.json", paths.calibration / "2999-01-01")
    assert by_id(client.get("/api/cameras").json())[0]["calib_day"] == "2026-01-01"
    assert client.get("/api/cameras", params={"take": "2026-01-01/99-99-99"}).status_code == 404


def test_frame_returns_jpeg(client):
    for overlay in (0, 1):
        r = client.get("/api/cameras/0/frame", params={"take": TAKE_ID, "n": 3, "overlay": overlay})
        assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
        img = cv2.imdecode(np.frombuffer(r.content, np.uint8), cv2.IMREAD_COLOR)
        assert img.shape[:2] == (720, 1280)


def test_discover_uses_injected_discovery(paths):
    class Fake:
        def __init__(self):
            self.all_cameras = [
                NS(id=0, position="BASELINE_NEAR", available=True, ip="10.0.0.5", health=NS(state="idle")),
                NS(id=1, position="NET_NEAR_LEFT", available=False, ip=None, health=None),
            ]

        def discover(self):
            return [self.all_cameras[0]]

    app = create_app(paths)
    app.dependency_overrides[get_discovery] = lambda: Fake()
    with TestClient(app) as c:
        rows = by_id(c.post("/api/cameras/discover").json())
    assert rows[0] == {"id": 0, "position": "BASELINE_NEAR", "available": True, "ip": "10.0.0.5", "state": "idle"}
    assert rows[1] == {"id": 1, "position": "NET_NEAR_LEFT", "available": False, "ip": None, "state": "offline"}


def test_watch_asks_the_monitor(client):
    seen = [{"id": 0, "state": "streaming"}]
    client.app.state.camera_monitor = NS(watch=lambda: seen, close=lambda: None)
    assert client.post("/api/cameras/watch").json() == seen
