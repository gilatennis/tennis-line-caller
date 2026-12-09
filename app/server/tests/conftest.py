import json
import shutil
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

SERVER = Path(__file__).resolve().parents[1]
REPO = SERVER.parents[1]
for p in (SERVER, REPO / "processing", REPO / "processing" / "tools"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from calibration import save_calibration  # noqa: E402
from replay_fixtures import fast_rally_dets, make_cal  # noqa: E402

from lineapp.config import Paths  # noqa: E402
from lineapp.main import create_app  # noqa: E402

TAKE_ID = "2026-01-01/10-00-00"
VIDEOS = {0: "camera_0_BASELINE_NEAR.mp4", 1: "camera_1_NET_NEAR_LEFT.mp4"}


def write_video(path: Path, n_frames: int) -> None:
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 30.0, (1280, 720))
    assert w.isOpened()
    for i in range(n_frames):
        img = np.zeros((720, 1280, 3), np.uint8)
        cv2.putText(img, str(i), (100, 400), cv2.FONT_HERSHEY_SIMPLEX, 10, (255, 255, 255), 20)
        w.write(img)
    w.release()


@pytest.fixture
def paths(tmp_path) -> Paths:
    take = tmp_path / "recordings" / TAKE_ID
    (take / "analysis").mkdir(parents=True)
    dets = fast_rally_dets()
    dets.to_csv(take / "analysis" / "detections.csv", index=False)
    (take / "take.json").write_text(json.dumps({"mode": "singles"}))
    n_frames = max(120, int(dets["frame"].max()) + 1)
    for name in VIDEOS.values():
        write_video(take / name, n_frames)
    calib = tmp_path / "calibration" / "2026-01-01"
    calib.mkdir(parents=True)
    for c in (0, 1):
        save_calibration(make_cal(c), calib / f"cam{c}.json")
    rig = json.loads((REPO / "cameras.json").read_text())
    assert len(rig["cameras"]) == 6
    (tmp_path / "cameras.json").write_text(json.dumps(rig, indent=2))
    return Paths(root=tmp_path, recordings=tmp_path / "recordings", calibration=tmp_path / "calibration",
                 rig_file=tmp_path / "cameras.json", db=tmp_path / "app.db", web_dist=tmp_path / "web" / "dist")


@pytest.fixture
def client(paths):
    with TestClient(create_app(paths)) as c:
        yield c
