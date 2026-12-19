import numpy as np

from linecaller.speed.strategies import CropsMotion, CropsRoundRobin, FullFrame

H, W = 720, 1280


def frame(balls=()):
    img = np.zeros((H, W, 3), np.uint8)
    for x, y in balls:
        img[int(y) - 3 : int(y) + 3, int(x) - 3 : int(x) + 3] = 255
    return img


class FakeDetector:
    """Finds the white squares in each image: a detector that sees exactly what is there."""

    def __init__(self):
        self.calls = []

    def detect(self, images):
        self.calls.append([im.shape[:2] for im in images])
        out = []
        for im in images:
            g = im[:, :, 0] > 0
            dets = []
            if g.any():
                import cv2

                n, _, _, cents = cv2.connectedComponentsWithStats(g.astype(np.uint8))
                dets = [(float(c[0]), float(c[1]), 0.9) for c in cents[1:n]]
            out.append(dets)
        return out


def near(dets, x, y, tol=2.0):
    return any(abs(dx - x) < tol and abs(dy - y) < tol for dx, dy, _ in dets)


def test_full_frame_calls_detector_once_per_set():
    det = FakeDetector()
    s = FullFrame(det)
    out = s.step(0, {c: frame([(100 + c, 200)]) for c in range(6)})
    assert len(det.calls) == 1 and len(det.calls[0]) == 6
    assert all(near(out[c], 100 + c, 200) for c in range(6))


def test_crops_follow_the_ball_after_reacquisition():
    full, crop = FakeDetector(), FakeDetector()
    s = CropsRoundRobin(full, crop, crop=384, reacquire_every=1)
    for f in range(12):
        x = 200 + 20 * f
        out = s.step(f, {2: frame([(x, 300)])})
        assert near(out[2], x, 300), f"frame {f}"
    # after the first full frame found it, the ball was followed by crops, not full frames
    assert sum(1 for c in crop.calls for shp in c if shp == (384, 384)) >= 10
    assert len(full.calls) <= 2


def test_lost_ball_returns_to_reacquisition():
    full, crop = FakeDetector(), FakeDetector()
    s = CropsRoundRobin(full, crop, crop=384, reacquire_every=1, max_miss=3)
    for f in range(3):
        s.step(f, {0: frame([(400 + 20 * f, 300)])})
    n_full = len(full.calls)
    for f in range(3, 12):
        s.step(f, {0: frame()})
    assert len(full.calls) > n_full


def test_camera_without_frame_is_skipped():
    det = FakeDetector()
    out = FullFrame(det).step(0, {0: frame([(50, 50)]), 3: None})
    assert 3 not in out and near(out[0], 50, 50)
    full, crop = FakeDetector(), FakeDetector()
    out = CropsRoundRobin(full, crop).step(0, {0: None, 1: frame([(50, 50)])})
    assert 0 not in out


def test_overlapping_crops_are_deduped():
    full, crop = FakeDetector(), FakeDetector()
    s = CropsRoundRobin(full, crop, crop=384, reacquire_every=1000)
    s.step(0, {0: frame([(500, 300), (510, 300)])})  # first set: full frame finds both balls
    for f in range(1, 4):
        out = s.step(f, {0: frame([(500 + 10 * f, 300), (510 + 10 * f, 300)])})
    # both crops cover both balls; each ball is reported once
    assert len(out[0]) == 2


def test_parked_ball_gets_no_crop():
    full, crop = FakeDetector(), FakeDetector()
    s = CropsRoundRobin(full, crop, crop=384, reacquire_every=1, park_frames=3)
    for f in range(6):
        s.step(f, {0: frame([(700, 500)])})
    n_crop = len(crop.calls)
    assert n_crop >= 1  # followed by crops while it was still a fresh track
    for f in range(6, 12):
        out = s.step(f, {0: frame([(700, 500)])})
        assert near(out[0], 700, 500)  # still reported, from full frames
    assert len(crop.calls) == n_crop


class StubMotion:
    def __init__(self, pts):
        self.pts = pts

    def push(self, cam, gray):
        return self.pts


def test_motion_candidates_become_crops():
    full, crop = FakeDetector(), FakeDetector()
    s = CropsMotion(full, crop, StubMotion([(500, 300)]), crop=384, full_every=1000)
    s.step(0, {0: frame()})  # the first set is a full-frame reacquisition
    out = s.step(1, {0: frame([(500, 300)])})
    assert crop.calls and crop.calls[0] == [(384, 384)]
    assert near(out[0], 500, 300)


def test_stats_count_images():
    full, crop = FakeDetector(), FakeDetector()
    s = CropsMotion(full, crop, StubMotion([(500, 300)]), crop=384, full_every=1)
    s.step(0, {0: frame([(500, 300)]), 1: frame([(500, 300)])})  # cam 0 full frame, cam 1 motion crop
    st = s.stats()
    assert st["full_images"] == 1 and st["crop_images"] == 1


def test_full_per_set_searches_several_untracked_cameras_in_one_call():
    full, crop = FakeDetector(), FakeDetector()
    s = CropsRoundRobin(full, crop, crop=384, reacquire_every=1, full_per_set=3)
    s.step(0, {c: frame() for c in range(6)})
    assert full.calls == [[(H, W)] * 3]


def test_full_per_set_never_repeats_or_searches_a_tracked_camera():
    full, crop = FakeDetector(), FakeDetector()
    s = CropsRoundRobin(full, crop, crop=384, reacquire_every=1, full_per_set=6)
    s.step(0, {0: frame([(100, 100)]), 1: frame()})  # camera 0 picks up a track here
    full.calls.clear()
    s.step(1, {0: frame([(102, 100)]), 1: frame()})
    assert full.calls == [[(H, W)]]  # only camera 1


def test_full_per_set_rotates_over_untracked_cameras():
    full, crop = FakeDetector(), FakeDetector()
    s = CropsRoundRobin(full, crop, crop=384, reacquire_every=1, full_per_set=2)
    searched = []
    for f in range(3):
        s.step(f, {c: frame() for c in range(6)})
        searched.append(set(s.last_full_cams))
    assert searched == [{0, 1}, {2, 3}, {4, 5}] and s.stats()["full_images"] == 6


# ---------------------------------------------------------------- cross-camera seeding


def _seeded_setup(cams_tracking, ball=(1.0, 1.2, 5.0), blob_cam=None, **kw):
    from linecaller.core.camera_pose import fit_pose
    from linecaller.speed.seeding import Seeder
    from linecaller.speed.strategies import CropsSeeded
    from tests.test_camera_pose import synthetic_calibration
    from tests.test_speed_seeding import rig

    poses = dict(rig)
    poses[3] = fit_pose(synthetic_calibration(f=700.0, centre=(0.0, 3.0, -17.0), look_at=(0.0, 0.0, 6.0))[0])
    b = np.array([ball])
    uv = {c: tuple(p.project(b)[0]) for c, p in poses.items()}
    assert all(np.isfinite(v).all() for v in uv.values())
    full, crop = FakeDetector(), FakeDetector()
    s = CropsSeeded(full, crop, Seeder(poses, crop=384), crop=384, reacquire_every=100, **kw)
    for c in cams_tracking:
        s._t(c).update(0, [(*uv[c], 0.9)])
    blob = None
    if blob_cam is not None:
        u, v = uv[blob_cam]
        blob = (u - 400.0 if u > 640 else u + 400.0, v)
        s._t(blob_cam).update(0, [(*blob, 0.9)])
    s._sets = 1  # not a full-frame set
    frames = {c: frame([uv[c]] + ([blob] if c == blob_cam else [])) for c in poses}
    return s, full, frames, uv


def test_untracked_camera_gets_a_crop_at_the_triangulated_ball():
    s, full, frames, uv = _seeded_setup((0, 1, 3))
    out = s.step(1, frames)
    assert near(out[2], *uv[2], tol=3.0)
    assert full.calls == []
    assert s.stats()["seed_crops"] == 1


def test_seed_total_is_capped_per_set():
    s, _, frames, uv = _seeded_setup((0, 1), max_seed_total=1)
    out = s.step(1, frames)
    assert s.stats()["seed_crops"] == 1
    assert near(out[2], *uv[2], tol=3.0) != near(out[3], *uv[3], tol=3.0)  # exactly one of the two found it


def test_seed_tracked_adds_a_crop_only_when_the_track_is_elsewhere():
    s, _, frames, uv = _seeded_setup((0, 1), blob_cam=2, seed_tracked=True)
    assert near(s.step(1, frames)[2], *uv[2], tol=3.0)
    s, _, frames, uv = _seeded_setup((0, 1), blob_cam=2, seed_tracked=False)
    assert not near(s.step(1, frames)[2], *uv[2], tol=3.0)


class ConfDetector(FakeDetector):
    """FakeDetector whose detections all carry one confidence."""

    def __init__(self, conf):
        super().__init__()
        self.conf = conf

    def detect(self, images):
        return [[(x, y, self.conf) for x, y, _ in d] for d in super().detect(images)]


def test_a_faint_detection_does_not_start_a_track():
    from linecaller.speed.strategies import _Tracks

    t = _Tracks(gate_px=100, max_miss=6, park_speed=1.5, park_frames=15, start_conf=0.45)
    t.update(0, [(300.0, 300.0, 0.3)])
    assert not t.has_live(1)
    t.update(1, [(300.0, 300.0, 0.6)])
    assert t.has_live(2)


def test_a_faint_detection_keeps_an_existing_track_alive():
    full, crop = FakeDetector(), ConfDetector(0.3)
    s = CropsRoundRobin(full, crop, crop=384, reacquire_every=1, max_miss=2, start_conf=0.45)
    for f in range(10):
        x = 200 + 20 * f
        out = s.step(f, {2: frame([(x, 300)])})
        assert near(out[2], x, 300), f"frame {f}"
    assert len(full.calls) == 1  # found once at full confidence, then followed on faint crop hits
