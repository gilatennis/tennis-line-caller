import numpy as np

from linecaller.core.camera_pose import fit_pose
from linecaller.speed.seeding import Seeder
from tests.test_camera_pose import synthetic_calibration

LOOK = (0.0, 0.0, 6.0)
rig = {
    c: fit_pose(synthetic_calibration(f=700.0, centre=pos, look_at=LOOK)[0])
    for c, pos in {0: (0.0, 3.0, 17.0), 1: (6.0, 1.0, 0.2), 2: (-6.0, 1.0, 0.2)}.items()
}


def obs_of(ball, cams):
    return {c: [tuple(rig[c].project(ball[None])[0])] for c in cams}


def dist(seed, uv):
    return float(np.hypot(seed[0] - uv[0], seed[1] - uv[1]))


def test_two_cameras_triangulate_into_the_third():
    ball = np.array([1.0, 1.2, 5.0])
    s = Seeder(rig, crop=384).seeds(obs_of(ball, cams=(0, 1)), cam=2)
    assert len(s) == 1 and s[0][2] == "tri" and dist(s[0], rig[2].project(ball[None])[0]) < 2.0


def test_one_camera_seeds_along_its_ray_and_covers_the_ball():
    ball = np.array([-2.0, 0.8, 9.0])
    s = Seeder(rig, crop=384, max_crops=3).seeds(obs_of(ball, cams=(0,)), cam=1)
    assert 1 <= len(s) <= 3 and all(k == "ray" for *_, k in s)
    assert min(dist(p, rig[1].project(ball[None])[0]) for p in s) <= 192


def test_inconsistent_pair_gives_no_triangulated_seed():
    obs = {0: obs_of(np.array([1.0, 1.0, 5.0]), (0,))[0], 1: obs_of(np.array([2.0, 3.0, 4.0]), (1,))[1]}  # rays 2.3 m apart
    assert all(k != "tri" for *_, k in Seeder(rig).seeds(obs, cam=2))


def test_near_parallel_rays_do_not_triangulate():
    s = Seeder(rig, min_angle_deg=90.0).seeds(obs_of(np.array([1.0, 1.2, 5.0]), cams=(0, 1)), cam=2)
    assert all(k != "tri" for *_, k in s)


def test_ball_outside_the_target_view_gives_no_seed():
    ball = np.array([0.0, 1.0, 22.0])  # behind camera 0's baseline position
    assert Seeder(rig).seeds(obs_of(ball, cams=(1, 2)), cam=0) == []


def test_the_target_cameras_own_observations_are_ignored():
    ball = np.array([1.0, 1.2, 5.0])
    with_own = obs_of(ball, cams=(0, 1, 2))
    assert Seeder(rig).seeds(with_own, cam=2) == Seeder(rig).seeds(obs_of(ball, cams=(0, 1)), cam=2)


def test_plan_for_several_cameras_matches_seeds_one_at_a_time():
    sd = Seeder(rig)
    for obs in (obs_of(np.array([1.0, 1.2, 5.0]), (0, 1, 2)), obs_of(np.array([-2.0, 0.8, 9.0]), (0,)),
                {0: obs_of(np.array([1.0, 1.0, 5.0]), (0,))[0], 1: obs_of(np.array([2.0, 3.0, 4.0]), (1,))[1]}):
        plan = sd.plan(obs, [0, 1, 2])
        for c in (0, 1, 2):
            assert plan[c] == sd.seeds({k: v for k, v in obs.items() if k != c}, c)


def test_a_nan_ray_does_not_suppress_other_cameras_ray_seeds():
    import copy

    bad = copy.copy(rig[1])
    bad.rays = lambda uv: (bad.centre, np.full((len(np.asarray(uv).reshape(-1, 2)), 3), np.nan))  # e.g. undistort failed
    ball = np.array([-2.0, 0.8, 9.0])
    obs = {0: obs_of(ball, (0,))[0], 1: [(640.0, 360.0)]}
    s = Seeder({**rig, 1: bad}, crop=384, max_crops=3).seeds(obs, cam=2)
    assert s and all(k == "ray" for *_, k in s)
