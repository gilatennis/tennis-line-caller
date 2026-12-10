"""BallTracker: a track past max_coast is dropped in the same tick, on every return path."""

from linecaller.detect.ball_tracker import BallTracker
from linecaller.detect.detection_types import Detection


def det(x, y, cam=0):
    return Detection(cam, [x, y, x + 10, y + 10], 0.9, 0)


def confirmed(tracker, cam=0):
    for _ in range(3):
        out = tracker.update(cam, [det(100, 100, cam)])
    assert [d.status for d in out] == ["confirmed"]
    return out[0].track_id


def test_update_without_detections_drops_track_past_max_coast():
    t = BallTracker(max_coast=2)
    confirmed(t)
    for _ in range(2):
        assert [d.status for d in t.update(0, [])] == ["coasting"]
    assert t.update(0, []) == []


def test_predict_drops_track_past_max_coast():
    t = BallTracker(max_coast=2)
    confirmed(t)
    for _ in range(2):
        assert [d.status for d in t.predict(0)] == ["coasting"]
    assert t.predict(0) == []


def test_update_with_far_detection_drops_old_track():
    t = BallTracker(max_coast=2)
    old = confirmed(t)
    for _ in range(3):
        out = t.update(0, [det(900, 900)])
    assert old not in [d.track_id for d in out]
