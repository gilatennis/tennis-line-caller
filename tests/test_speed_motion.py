import numpy as np

from linecaller.speed.motion import MotionPrefilter


def blank():
    return np.zeros((720, 1280), np.uint8)


def with_square(img, x, y, s=6):
    img = img.copy()
    img[y : y + s, x : x + s] = 255
    return img


def test_first_frame_has_no_candidates():
    assert MotionPrefilter().push(0, with_square(blank(), 400, 300)) == []


def test_moving_square_is_found():
    m = MotionPrefilter()
    m.push(0, blank())
    got = m.push(0, with_square(blank(), 400, 300))
    assert len(got) == 1
    assert abs(got[0][0] - 403) < 4 and abs(got[0][1] - 303) < 4


def test_static_scene_gives_nothing():
    m = MotionPrefilter()
    f = with_square(blank(), 400, 300)
    m.push(0, f)
    assert m.push(0, f) == []


def test_large_change_is_ignored():
    m = MotionPrefilter()
    m.push(0, blank())
    big = blank()
    big[100:300, 100:300] = 255
    assert m.push(0, big) == []


def test_candidates_capped():
    m = MotionPrefilter()
    m.push(0, blank())
    f = blank()
    for i in range(10):
        f = with_square(f, 100 + 100 * i, 300)
    assert len(m.push(0, f)) == 4


def test_cameras_are_independent():
    m = MotionPrefilter()
    m.push(0, blank())
    assert m.push(1, with_square(blank(), 400, 300)) == []
