"""Speed benchmark for real-time detection (roadmap "Next" step 3).

  speed_bench.py micro [--sizes 1280 384 256] [--batches 1 6 12] [--backends torch onnx-rocm] [--runs 100]
"""

import argparse
import threading
from pathlib import Path

import cv2

from linecaller.paths import REPO_ROOT as ROOT
from linecaller.speed.batch_detector import BACKENDS, BatchDetector
from linecaller.speed.timing import Timer, summarize

MODEL = ROOT / "models" / "ball_detection" / "weights" / "best.pt"
SAMPLE_TAKE = ROOT / "recordings" / "2026-09-15" / "11-05-57"
SAMPLE_CAM, SAMPLE_FRAME = 2, 1614  # a frame with two balls in view
WARMUP = 10


def _videos(take: Path) -> list[Path]:
    return sorted(take.glob("camera_*.mp4"))


def _sample_frame():
    v = next(p for p in _videos(SAMPLE_TAKE) if p.name.startswith(f"camera_{SAMPLE_CAM}_"))
    cap = cv2.VideoCapture(str(v))
    cap.set(cv2.CAP_PROP_POS_FRAMES, SAMPLE_FRAME)
    ok, frame = cap.read()
    if not ok:
        raise SystemExit(f"cannot read frame {SAMPLE_FRAME} of {v}")
    return frame


def _crop(frame, size):
    h, w = frame.shape[:2]
    y0, x0 = (h - size) // 2, (w - size) // 2
    return frame[y0 : y0 + size, x0 : x0 + size].copy()


def _bench_detector(frame, backend, half, size, batch, runs):
    img = frame if size >= frame.shape[1] else _crop(frame, size)
    imgs = [img] * batch
    det = BatchDetector(str(MODEL), imgsz=size, backend=backend, half=half, batch=batch)
    for _ in range(WARMUP):
        det.detect(imgs)
    ms = []
    for _ in range(runs):
        with Timer() as t:
            det.detect(imgs)
        ms.append(t.ms)
    s = summarize(ms)
    return s["p50"], s["p95"], s["p50"] / batch, 1000.0 * batch / s["p50"]


def _decode_ms(path: Path, frames: int, use_av: bool) -> float:
    if use_av:
        import av

        with av.open(str(path)) as c:
            st = c.streams.video[0]
            st.thread_count = 1
            it = c.decode(st)
            with Timer(sync=False) as t:
                for _ in range(frames):
                    next(it).to_ndarray(format="bgr24")
        return t.ms / frames
    cap = cv2.VideoCapture(str(path))
    with Timer(sync=False) as t:
        for _ in range(frames):
            cap.read()
    return t.ms / frames


def _decode_parallel_fps(paths: list[Path], frames: int) -> float:
    def work(p):
        cap = cv2.VideoCapture(str(p))
        for _ in range(frames):
            cap.read()

    threads = [threading.Thread(target=work, args=(p,)) for p in paths]
    with Timer(sync=False) as t:
        for th in threads:
            th.start()
        for th in threads:
            th.join()
    return 1000.0 * frames * len(paths) / t.ms


def micro(a) -> str:
    frame = _sample_frame()
    lines = [
        f"micro benchmark: model {MODEL.name}, sample {SAMPLE_TAKE.name} cam {SAMPLE_CAM} frame {SAMPLE_FRAME}, "
        f"{a.runs} runs after {WARMUP} warm-up",
        "",
        f"{'backend':14s} {'prec':4s} {'size':>5s} {'batch':>5s} {'p50 ms':>8s} {'p95 ms':>8s} {'ms/img':>7s} {'img/s':>7s}",
    ]
    print("\n".join(lines), flush=True)
    for backend in a.backends:
        for half in (False, True):
            for size in a.sizes:
                for batch in a.batches:
                    head = f"{backend:14s} {'fp16' if half else 'fp32':4s} {size:5d} {batch:5d}"
                    try:
                        p50, p95, per, ips = _bench_detector(frame, backend, half, size, batch, a.runs)
                        row = f"{head} {p50:8.2f} {p95:8.2f} {per:7.2f} {ips:7.1f}"
                    except Exception as e:  # record and move on: one failing cell must not end the run
                        row = f"{head} skipped: {type(e).__name__}: {str(e).splitlines()[0][:100]}"
                    print(row, flush=True)
                    lines.append(row)
    vids = _videos(SAMPLE_TAKE)
    n = a.decode_frames
    dec = [
        "",
        f"decode, 1280x720 H.264, {n} frames per video:",
        f"  cv2.VideoCapture, 1 video:      {_decode_ms(vids[0], n, False):6.2f} ms/frame",
        f"  PyAV (1 thread), 1 video:       {_decode_ms(vids[0], n, True):6.2f} ms/frame",
        f"  cv2.VideoCapture, {len(vids)} videos / {len(vids)} threads: {_decode_parallel_fps(vids, n):7.1f} frames/s total",
    ]
    print("\n".join(dec))
    return "\n".join(lines + dec) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("micro", help="raw detector and decode throughput")
    m.add_argument("--sizes", type=int, nargs="+", default=[1280, 384, 256])
    m.add_argument("--batches", type=int, nargs="+", default=[1, 6, 12])
    m.add_argument("--backends", nargs="+", choices=BACKENDS, default=list(BACKENDS))
    m.add_argument("--runs", type=int, default=100)
    m.add_argument("--decode-frames", type=int, default=300)
    m.add_argument("--out", help="also write the table to this file")
    a = ap.parse_args(argv)
    if a.cmd == "micro":
        txt = micro(a)
        if a.out:
            Path(a.out).write_text(txt)


if __name__ == "__main__":
    main()
