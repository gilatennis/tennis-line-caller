from linecaller.speed.scaled import ScaledDetector
from tests.test_speed_strategies import FakeDetector, frame, near


def test_scaled_detections_come_back_in_full_resolution():
    img = frame([(640, 360), (1000, 600)])  # 1280x720
    out = ScaledDetector(FakeDetector(), 640).detect([img])[0]
    assert near(out, 640, 360, tol=3.0) and near(out, 1000, 600, tol=3.0)


def test_scaled_detector_feeds_the_reduced_image():
    fake = FakeDetector()
    ScaledDetector(fake, 800).detect([frame(), frame()])
    assert fake.calls == [[(450, 800), (450, 800)]]


def test_full_size_passes_the_frame_through():
    fake = FakeDetector()
    ScaledDetector(fake, 1280).detect([frame()])
    assert fake.calls == [[(720, 1280)]]
