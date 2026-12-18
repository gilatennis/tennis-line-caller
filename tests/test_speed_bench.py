import csv

import cv2
import numpy as np

from linecaller.core import schema


def _video(path, n, w=320, h=240):
    vw = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 30, (w, h))
    for i in range(n):
        img = np.zeros((h, w, 3), np.uint8)
        img[100:106, 10 + 5 * i : 16 + 5 * i] = 255
        vw.write(img)
    vw.release()


class Echo:
    """A strategy that reports one detection per camera that had a frame."""

    def __init__(self):
        self.seen = []

    def step(self, f, frames):
        self.seen.append({c: v is not None for c, v in frames.items()})
        return {c: [(float(f), float(c), 0.5)] for c, v in frames.items() if v is not None}

    def stats(self):
        return {"full_images": 0, "crop_images": 0, "detector_calls": 0}


def test_run_strategy_handles_a_shorter_camera(tmp_path):
    from linecaller.tools.speed_bench import run_strategy

    _video(tmp_path / "camera_0_BASELINE_NEAR.mp4", 10)
    _video(tmp_path / "camera_1_NET_NEAR_LEFT.mp4", 6)
    s = Echo()
    rows, timing = run_strategy(tmp_path, s)
    assert len(s.seen) == 10
    assert s.seen[7] == {0: True, 1: False}
    assert sum(1 for r in rows if r[0] == 1) == 6 and sum(1 for r in rows if r[0] == 0) == 10
    assert timing["sets"] == 10 and timing["step_ms"]["n"] == 10


def test_run_strategy_respects_seconds(tmp_path):
    from linecaller.tools.speed_bench import run_strategy

    _video(tmp_path / "camera_0_BASELINE_NEAR.mp4", 30)
    rows, timing = run_strategy(tmp_path, Echo(), seconds=0.5, fps=30.0)
    assert timing["sets"] == 15


def test_write_detections_matches_schema(tmp_path):
    from linecaller.tools.speed_bench import write_detections

    write_detections(tmp_path / "detections.csv", [[2, 7, "det", "10.0", "20.0", "0.900", ""]])
    df = schema.read_detections(tmp_path / "detections.csv")
    assert list(df.columns) == schema.names(schema.DETECTIONS)
    assert df.iloc[0].cx == 10.0 and df.iloc[0].camera_id == 2
