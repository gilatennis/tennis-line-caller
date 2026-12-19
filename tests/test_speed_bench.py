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


def test_detections_kept_counts_matches():
    import pandas as pd

    from linecaller.tools.speed_bench import detections_kept

    cols = schema.names(schema.DETECTIONS)
    full = pd.DataFrame(
        [
            [0, 100, "det", 10.0, 10.0, 0.9, ""],
            [0, 101, "det", 20.0, 10.0, 0.9, ""],
            [1, 101, "det", 50.0, 50.0, 0.9, ""],
            [1, 104, "det", 60.0, 50.0, 0.9, ""],
            [1, 300, "det", 60.0, 50.0, 0.9, ""],  # far from the bounce: not counted
        ],
        columns=cols,
    )
    strat = pd.DataFrame(
        [
            [0, 100, "det", 11.0, 11.0, 0.9, ""],  # within 3 px
            [0, 101, "det", 20.0, 10.0, 0.9, ""],
            [1, 101, "det", 50.0, 58.0, 0.9, ""],  # 8 px off: not kept
            [0, 104, "det", 60.0, 50.0, 0.9, ""],  # wrong camera
            [1, 104, "det", 61.0, 50.0, 0.9, ""],
        ],
        columns=cols,
    )
    assert detections_kept(full, strat, bounce_frames=[102.0], window=5.0) == (3, 4)


def test_moving_reference_drops_static_rows():
    import pandas as pd

    from linecaller.tools.speed_bench import moving_reference

    # camera 0: a ball sitting at (100, 100) for 40 frames (static) and one moving ball
    # camera 1: the same still spot must be judged on camera 1's rows only
    rows = [[0, f, "det", 100.0, 100.0, 0.9, ""] for f in range(40)]
    rows += [[0, f, "det", 300.0 + 20 * f, 200.0, 0.9, ""] for f in range(40)]
    rows += [[1, 5, "det", 100.0, 100.0, 0.9, ""]]
    full = pd.DataFrame(rows, columns=schema.names(schema.DETECTIONS))
    ref = moving_reference(full, fps=30.0)
    assert set(ref[ref.camera_id == 0].cx) == {300.0 + 20 * f for f in range(40)}
    assert len(ref[ref.camera_id == 1]) == 1


def test_moving_reference_drops_a_flickering_spot_that_recurs_across_the_take():
    import pandas as pd

    from linecaller.tools.speed_bench import moving_reference

    # a false detection at (500, 300) every 20 frames for 2000 frames: too sparse for the
    # static rule (1 neighbour in +-15 frames) but the same spot on 100 frames
    rows = [[0, f, "det", 500.0 + (f % 3), 300.0, 0.6, ""] for f in range(0, 2000, 20)]
    # a real ball crossing that spot once, and flying elsewhere
    rows += [[0, f, "det", 300.0 + 20 * (f - 1000), 300.0, 0.9, ""] for f in range(1001, 1021)]
    full = pd.DataFrame(rows, columns=schema.names(schema.DETECTIONS))
    ref = moving_reference(full, fps=30.0)
    # the ball's frame 1010 sits exactly on the spot (cx 500) and goes with it: position alone can't tell
    assert set(ref.frame) == set(range(1001, 1021)) - {1010}


def test_moving_reference_ignores_non_det_rows():
    import pandas as pd

    from linecaller.tools.speed_bench import moving_reference

    full = pd.DataFrame([[0, 1, "marker", 0.0, 0.0, 0.0, ""]], columns=schema.names(schema.DETECTIONS))
    assert moving_reference(full, fps=30.0).empty


def test_run_strategy_cams_keeps_only_those_cameras(tmp_path):
    from linecaller.tools.speed_bench import run_strategy

    for c, name in ((0, "BASELINE_NEAR"), (1, "NET_NEAR_LEFT"), (5, "BASELINE_FAR")):
        _video(tmp_path / f"camera_{c}_{name}.mp4", 5)
    s = Echo()
    rows, timing = run_strategy(tmp_path, s, fps=30.0, cams=[0, 1])
    assert s.seen == [{0: True, 1: True}] * 5 and timing["sets"] == 5
    assert {r[0] for r in rows} == {0, 1}


def test_match_tolerance_scales_with_the_search_size():
    from linecaller.tools.speed_bench import match_tolerance

    assert match_tolerance({"full_size": 800}, None) == 4.8
    assert match_tolerance({"full_size": 1280}, None) == 3.0
    assert match_tolerance({}, None) == 3.0  # runs from before --full-size
    assert match_tolerance({"full_size": 800}, 3.0) == 3.0  # an explicit --tol-px wins


def test_recurring_mask_counts_recurrences_at_30_fps():
    import pandas as pd

    from linecaller.tools.speed_bench import RECUR_N, recurring_mask

    frames = np.arange(RECUR_N + 10) * 100  # one fixed spot, far apart in time
    g = pd.DataFrame({"frame": frames, "cx": 500.0, "cy": 300.0})
    assert recurring_mask(g, 30).all()  # 50 recurrences >= 40
    assert not recurring_mask(g, 60).any()  # at 60 fps the same spot needs 80
