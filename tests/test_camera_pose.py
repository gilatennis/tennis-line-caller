from pathlib import Path

import numpy as np
import pytest

from linecaller.core.calibration import CameraCalibration
from linecaller.core.camera_pose import fit_pose, load_poses

REPO_ROOT = Path(__file__).resolve().parents[1]


def synthetic_calibration(f, centre, look_at):
    """A camera at `centre` (world (x, h, z)) looking at `look_at`, as a court calibration."""
    C = np.asarray(centre, float)
    fwd = np.asarray(look_at, float) - C
    fwd /= np.linalg.norm(fwd)
    right = np.cross(fwd, [0.0, 1.0, 0.0])
    right /= np.linalg.norm(right)
    down = np.cross(fwd, right)
    R = np.stack([right, down, fwd])
    t = -R @ C
    K = np.array([[f, 0, 640.0], [0, f, 360.0], [0, 0, 1.0]])
    H = K @ np.column_stack([R[:, 0], R[:, 2], t])
    cal = CameraCalibration(
        camera_id=9, image_size=(1280, 720), H=H / H[2, 2], k1=0.0, k2=0.0,
        center=(640.0, 360.0), rms_px=0.0, residuals=[], flags=[], points=[], lines=[],
    )
    return cal, f, C


def test_fit_recovers_a_synthetic_camera():
    cal, f, centre = synthetic_calibration(f=700.0, centre=(6.0, 1.0, 0.2), look_at=(0.0, 0.0, 8.0))
    pose = fit_pose(cal)
    assert abs(pose.f - f) / f < 0.01 and np.linalg.norm(pose.centre - centre) < 0.05


def test_ray_and_project_round_trip():
    pose = fit_pose(synthetic_calibration(f=700.0, centre=(0.0, 3.0, 17.0), look_at=(0, 0, 0))[0])
    o, d = pose.ray((500.0, 300.0))
    for depth in (5.0, 20.0):
        assert np.allclose(pose.project((o + depth * d)[None])[0], (500.0, 300.0), atol=0.5)


def test_behind_the_camera_projects_to_nan():
    pose = fit_pose(synthetic_calibration(f=700.0, centre=(0.0, 3.0, 17.0), look_at=(0, 0, 0))[0])
    assert np.isnan(pose.project(np.array([[0.0, 1.0, 30.0]]))).all()


def test_court_points_project_back_through_the_calibration():
    # the fitted pose must agree with the homography on the court plane (h = 0)
    from linecaller.core.calibration import court_to_image

    cal = synthetic_calibration(f=700.0, centre=(0.0, 3.0, 17.0), look_at=(0, 0, 0))[0]
    pose = fit_pose(cal)
    xz = np.array([[0.0, 0.0], [4.1, -11.9], [-4.1, 6.4]])
    X = np.column_stack([xz[:, 0], np.zeros(3), xz[:, 1]])
    assert np.allclose(pose.project(X), court_to_image(cal, xz), atol=0.5)


@pytest.mark.skipif(not (REPO_ROOT / "calibration" / "2026-09-15").is_dir(), reason="no rig calibration")
def test_real_rig_poses_are_plausible():
    poses = load_poses(REPO_ROOT / "calibration" / "2026-09-15")
    assert sorted(poses) == [0, 1, 2, 3, 4, 5]
    for c, p in poses.items():
        assert 0.5 < p.centre[1] < 4.0, c  # heights above the court
        assert p.plane_rms_px < 20.0, c
    for c in (1, 2, 3, 4):
        assert 5.0 < abs(poses[c].centre[0]) < 7.0  # net posts
