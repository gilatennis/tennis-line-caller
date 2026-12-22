import cv2
import pytest

from linecaller.paths import REPO_ROOT

MODEL = REPO_ROOT / "models" / "ball_detection" / "weights" / "best.pt"
VIDEO = next(iter(sorted((REPO_ROOT / "recordings" / "2026-09-15" / "11-05-57").glob("camera_2_*.mp4"))), None)

pytestmark = pytest.mark.skipif(not MODEL.exists() or VIDEO is None, reason="model or take video missing")


@pytest.fixture(scope="module")
def img():
    cap = cv2.VideoCapture(str(VIDEO))
    cap.set(cv2.CAP_PROP_POS_FRAMES, 1614)
    ok, frame = cap.read()
    assert ok
    return frame


def _close(a, b, px, dc):
    assert len(a) == len(b)
    for (x, y, c), (x0, y0, c0) in zip(sorted(a), sorted(b)):
        assert abs(x - x0) < px and abs(y - y0) < px and abs(c - c0) < dc


def test_batch_matches_single_on_same_images(img):
    from linecaller.speed.batch_detector import BatchDetector

    single = BatchDetector(str(MODEL), imgsz=1280).detect([img])[0]
    assert single, "frame 1614 of cam 2 should show a ball"
    batched = BatchDetector(str(MODEL), imgsz=1280, batch=3).detect([img, img, img])
    assert len(batched) == 3
    for dets in batched:
        _close(dets, single, 1.0, 0.02)


def test_half_close_to_full_precision(img):
    from linecaller.speed.batch_detector import BatchDetector

    full = BatchDetector(str(MODEL), imgsz=1280).detect([img])[0]
    half = BatchDetector(str(MODEL), imgsz=1280, half=True).detect([img])[0]
    _close(half, full, 1.5, 0.05)


@pytest.mark.parametrize("backend", ["onnx-rocm", "onnx-migraphx"])
def test_onnx_close_to_torch(img, backend):
    from linecaller.speed.batch_detector import BatchDetector

    ref = BatchDetector(str(MODEL), imgsz=1280).detect([img])[0]
    det = BatchDetector(str(MODEL), imgsz=1280, backend=backend, batch=2)
    try:
        got = det.detect([img, img, img])
    except RuntimeError as e:
        if "failed to load" in str(e):
            pytest.skip(str(e))
        raise
    assert (
        det.providers[0]
        == {"onnx-rocm": "ROCMExecutionProvider", "onnx-migraphx": "MIGraphXExecutionProvider"}[backend]
    )
    assert len(got) == 3
    for dets in got:
        _close(dets, ref, 1.5, 0.05)


def test_onnx_crop_coordinates_are_crop_pixels(img):
    from linecaller.speed.batch_detector import BatchDetector

    ref = BatchDetector(str(MODEL), imgsz=1280).detect([img])[0]
    cx, cy, _ = ref[0]
    x0 = min(max(int(cx) - 192, 0), img.shape[1] - 384)
    y0 = min(max(int(cy) - 192, 0), img.shape[0] - 384)
    crop = img[y0 : y0 + 384, x0 : x0 + 384]
    got = BatchDetector(str(MODEL), imgsz=384, backend="onnx-rocm").detect([crop])[0]
    assert any(abs(x + x0 - cx) < 2.0 and abs(y + y0 - cy) < 2.0 for x, y, _ in got)


@pytest.mark.parametrize("half", [False, True])
def test_torch_graph_close_to_torch(img, half):
    from linecaller.speed.batch_detector import BatchDetector

    ref = BatchDetector(str(MODEL), imgsz=1280).detect([img])[0]
    got = BatchDetector(str(MODEL), imgsz=1280, backend="torch-graph", half=half, batch=2).detect([img, img, img])
    assert len(got) == 3
    for dets in got:
        _close(dets, ref, 1.5, 0.05)


def test_torch_graph_crops_padded_batch(img):
    from linecaller.speed.batch_detector import BatchDetector

    ref = BatchDetector(str(MODEL), imgsz=1280).detect([img])[0]
    cx, cy, _ = ref[0]
    x0 = min(max(int(cx) - 192, 0), img.shape[1] - 384)
    y0 = min(max(int(cy) - 192, 0), img.shape[0] - 384)
    crop = img[y0 : y0 + 384, x0 : x0 + 384]
    blank = crop * 0
    det = BatchDetector(str(MODEL), imgsz=384, backend="torch-graph", half=True, batch=6)
    got = det.detect([blank, crop])  # 2 images into a batch-6 graph
    assert len(got) == 2 and got[0] == []
    assert any(abs(x + x0 - cx) < 2.0 and abs(y + y0 - cy) < 2.0 for x, y, _ in got[1])


def test_torch_graph_uses_smallest_bucket(img):
    from linecaller.speed.batch_detector import BatchDetector

    det = BatchDetector(str(MODEL), imgsz=384, backend="torch-graph", half=True, batch=12)
    crop = img[:384, :384]
    det.detect([crop])
    det.detect([crop] * 5)
    assert sorted(det.graph_buckets) == [1, 6]


def test_warmup_captures_every_bucket(img):
    from linecaller.speed.batch_detector import BatchDetector

    det = BatchDetector(str(MODEL), imgsz=384, backend="torch-graph", half=True, batch=6)
    det.warmup((384, 384))
    assert sorted(det.graph_buckets) == [1, 2, 4, 6]


def test_torch_graph_survives_later_captures_and_memory_reuse(img):
    # Each captured graph must keep the YOLO head's anchors/strides alive: capturing another
    # bucket replaces them, and the freed memory reused by other GPU work zeroed every box
    # coordinate of the earlier graph (phantom detections at (0, 0)).
    import torch

    from linecaller.speed.batch_detector import BatchDetector

    det = BatchDetector(str(MODEL), imgsz=1280, backend="torch-graph", half=True, batch=6)
    ref = det.detect([img])[0]  # captures bucket 1
    assert ref
    for n in (2, 4, 6):  # captures buckets 2, 4, 6
        det.detect([img] * n)
    junk = [torch.zeros(k, dtype=torch.float16, device="cuda") for k in (19320, 38640) * 300]
    got = det.detect([img])[0]
    del junk
    _close(got, ref, 1.0, 0.01)


def test_torch_graph_confidence_matches_torch_on_letterboxed_frame():
    # 720-high frames are padded to 736. Padding must match ultralytics' letterbox (grey 114,
    # split top/bottom), or confidences drop: this ball scored 0.67 eager but 0.46 with black
    # bottom padding, below the 0.45-ish thresholds the strategies rely on.
    from linecaller.speed.batch_detector import BatchDetector

    video = next((REPO_ROOT / "recordings" / "2026-09-15" / "10-58-29").glob("camera_1_*.mp4"))
    cap = cv2.VideoCapture(str(video))
    frame = [cap.read()[1] for _ in range(8)][7]
    ref = BatchDetector(str(MODEL), imgsz=1280, half=True).detect([frame])[0]
    got = BatchDetector(str(MODEL), imgsz=1280, backend="torch-graph", half=True).detect([frame])[0]
    assert ref
    _close(got, ref, 1.5, 0.05)


def test_graph_resize_on_gpu_matches_cpu_resize(img):
    """detect(images, resize=(h, w)) shrinks on the GPU; it must find what a cv2.INTER_AREA shrink
    finds, in the small image's pixels."""
    from linecaller.speed.batch_detector import BatchDetector

    det = BatchDetector(str(MODEL), imgsz=800, backend="torch-graph", half=True, batch=6)
    cpu = det.detect([cv2.resize(img, (800, 450), interpolation=cv2.INTER_AREA)])[0]
    gpu = det.detect([img], resize=(450, 800))[0]
    assert cpu, "sample frame should have a ball at 800 px"
    _close(gpu, cpu, px=1.0, dc=0.05)


def test_live_ball_finder_is_fp16_graph_warmed_and_matches_torch(img):
    from linecaller.speed.batch_detector import BatchDetector, live_ball_finder

    det = live_ball_finder()
    assert (det.backend, det.half, det.imgsz) == ("torch-graph", True, 1280)
    assert sorted(det.graph_buckets) == [1, 2, 4]  # captured before the first live frame
    ref = BatchDetector(str(MODEL), imgsz=1280).detect([img])[0]
    got = det.detect([img, img, img])
    assert len(got) == 3 and len(det.graph_buckets) == 3  # 3 images reuse the 4 bucket
    for dets in got:
        _close(dets, ref, 1.5, 0.05)
