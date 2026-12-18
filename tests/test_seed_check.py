import numpy as np
import pandas as pd

from linecaller.tools.seed_check import coverage
from tests.test_speed_seeding import obs_of, rig


def moving_frames(cams, start=(-1.0, 1.2, 5.0)):
    rows = []
    for f in range(10):
        ball = np.array(start) + [0.2 * f, 0.0, 0.0]
        for c, pts in obs_of(ball, cams).items():
            rows += [{"camera_id": c, "frame": f, "cx": x, "cy": y} for x, y in pts]
    return pd.DataFrame(rows)


def test_three_cameras_all_triangulated_and_covered():
    cov = coverage(moving_frames((0, 1, 2)), rig, crop=384, max_crops=3)
    assert len(cov) == 30
    assert cov.covered.all() and (cov.kind == "tri").all()
    assert set(cov.columns) >= {"camera_id", "frame", "kind", "n_seeds", "covered"}


def test_one_other_camera_falls_back_to_ray_seeds():
    # a far-court ball: camera 0's ray is short in camera 2 (near the net it would need > 3 crops)
    cov = coverage(moving_frames((0, 2), start=(-2.0, 0.8, 9.0)), rig, crop=384, max_crops=3)
    assert (cov[cov.camera_id == 2].kind == "ray").all()
    assert cov[cov.camera_id == 2].covered.all()


def test_a_lone_camera_has_no_rows_and_frames_filter():
    lone = moving_frames((0,))
    assert coverage(lone, rig, crop=384, max_crops=3).empty
    cov = coverage(moving_frames((0, 1, 2)), rig, crop=384, max_crops=3, frames={2, 3})
    assert sorted(cov.frame.unique()) == [2, 3]
