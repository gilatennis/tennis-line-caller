#!/usr/bin/env python3
"""
Benchmark YOLO ball-detection inference latency on the active device.

Measures mean / median / p95 / min / max ms-per-inference at each imgsz,
with proper warmup and CUDA/ROCm sync. Single image, single detection call
per timed run — no I/O, no batching.

Usage:
  python processing/scripts/bench_yolo.py
  python processing/scripts/bench_yolo.py --sizes 640 960 1280 --runs 100
  python processing/scripts/bench_yolo.py --device cpu
"""

import argparse
import statistics
import sys
import time
from pathlib import Path

import torch
from ultralytics import YOLO

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MODEL = PROJECT_ROOT / "models" / "ball_detection" / "weights" / "best.pt"
DEFAULT_IMAGE = (
    PROJECT_ROOT
    / "models"
    / "ball_detection"
    / "datasets"
    / "tennis_ball_v2"
    / "images"
    / "test"
    / "BASELINE_NEAR_12-59-45_frame_6955.jpg"
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Benchmark YOLO ball detection inference latency.")
    parser.add_argument(
        "--model",
        type=str,
        default=str(DEFAULT_MODEL),
        help=f"Path to YOLO weights (default: {DEFAULT_MODEL})",
    )
    parser.add_argument(
        "--image",
        type=str,
        default=str(DEFAULT_IMAGE),
        help=f"Path to a test image (default: {DEFAULT_IMAGE})",
    )
    parser.add_argument(
        "--sizes",
        type=int,
        nargs="+",
        default=[960, 1280],
        help="imgsz values to benchmark (default: 960 1280)",
    )
    parser.add_argument(
        "--runs",
        type=int,
        default=100,
        help="Timed runs per size (default: 100)",
    )
    parser.add_argument(
        "--warmup",
        type=int,
        default=5,
        help="Untimed warmup runs per size (default: 5)",
    )
    parser.add_argument(
        "--conf",
        type=float,
        default=0.25,
        help="Confidence threshold passed to inference (default: 0.25)",
    )
    parser.add_argument(
        "--device",
        type=str,
        default="auto",
        help="Device for inference: auto | 0 | cpu (default: auto)",
    )
    return parser.parse_args()


def resolve_device(device: str) -> str:
    if device != "auto":
        return device
    if torch.cuda.is_available():
        return "0"
    return "cpu"


def print_device_info(device: str) -> None:
    print("=== Device ===")
    print(f"Torch: {torch.__version__}")
    try:
        import ultralytics

        print(f"Ultralytics: {ultralytics.__version__}")
    except Exception:
        pass
    if device == "cpu":
        print("Device: cpu (CUDA/ROCm not available)")
        return
    if torch.cuda.is_available():
        try:
            name = torch.cuda.get_device_name(0)
            cap = torch.cuda.get_device_capability(0)
            total_mem = torch.cuda.get_device_properties(0).total_memory / (1024**3)
            print(f"Device: {name} (cap {cap[0]}.{cap[1]}, {total_mem:.1f} GB)")
            print(f"CUDA available (ROCm maps here): {torch.cuda.is_available()}")
        except Exception as exc:
            print(f"Device query failed: {exc}")
    else:
        print("Device: cpu")


def sanity_check(model: YOLO, image_path: Path, imgsz: int, conf: float, device: str) -> None:
    print(f"\n=== Sanity check (imgsz={imgsz}, conf={conf}) ===")
    results = model(str(image_path), imgsz=imgsz, conf=conf, device=device, verbose=False)
    if not results or results[0].boxes is None or len(results[0].boxes) == 0:
        print("Detections: 0 (no balls found — check model/image)")
        return
    boxes = results[0].boxes
    confs = [float(c) for c in boxes.conf]
    print(f"Detections: {len(confs)}")
    for i, c in enumerate(sorted(confs, reverse=True)[:5]):
        print(f"  #{i + 1}  conf={c:.3f}")


def time_one(model: YOLO, image_path: Path, imgsz: int, conf: float, device: str) -> float:
    if torch.cuda.is_available():
        torch.cuda.synchronize()
    t0 = time.perf_counter()
    model(str(image_path), imgsz=imgsz, conf=conf, device=device, verbose=False)
    if torch.cuda.is_available():
        torch.cuda.synchronize()
    return (time.perf_counter() - t0) * 1000.0


def benchmark_size(
    model: YOLO,
    image_path: Path,
    imgsz: int,
    conf: float,
    device: str,
    warmup: int,
    runs: int,
) -> dict:
    for _ in range(warmup):
        time_one(model, image_path, imgsz, conf, device)
    samples = [time_one(model, image_path, imgsz, conf, device) for _ in range(runs)]
    samples_sorted = sorted(samples)
    p95_idx = max(0, int(round(0.95 * (len(samples_sorted) - 1))))
    return {
        "size": imgsz,
        "mean": statistics.mean(samples),
        "median": statistics.median(samples),
        "p95": samples_sorted[p95_idx],
        "min": min(samples),
        "max": max(samples),
        "samples": samples,
    }


def print_table(results: list, budget_ms: float) -> None:
    print("\n=== Latency (ms / inference) ===")
    header = f"{'size':>6}  {'mean':>8}  {'median':>8}  {'p95':>8}  {'min':>8}  {'max':>8}  {'fits_60fps':>10}"
    print(header)
    print("-" * len(header))
    for r in results:
        fits = "yes" if r["p95"] <= budget_ms else "no"
        print(
            f"{r['size']:>6}  {r['mean']:>8.2f}  {r['median']:>8.2f}  {r['p95']:>8.2f}  "
            f"{r['min']:>8.2f}  {r['max']:>8.2f}  {fits:>10}"
        )
    print(f"\nBudget reference: 60 fps tick = {budget_ms:.2f} ms")


def print_csv(results: list) -> None:
    print("\n=== CSV (paste into a sheet) ===")
    print("imgsz,mean_ms,median_ms,p95_ms,min_ms,max_ms")
    for r in results:
        print(f"{r['size']},{r['mean']:.3f},{r['median']:.3f},{r['p95']:.3f},{r['min']:.3f},{r['max']:.3f}")


def main() -> int:
    args = parse_args()

    model_path = Path(args.model)
    image_path = Path(args.image)
    if not model_path.exists():
        print(f"ERROR: model not found: {model_path}", file=sys.stderr)
        return 1
    if not image_path.exists():
        print(f"ERROR: image not found: {image_path}", file=sys.stderr)
        return 1

    device = resolve_device(args.device)
    print_device_info(device)

    print(f"\nModel: {model_path}")
    print(f"Image: {image_path}")
    print(f"Sizes: {args.sizes}")
    print(f"Runs per size: {args.runs} (warmup: {args.warmup})")

    print("\nLoading model...")
    t_load = time.perf_counter()
    model = YOLO(str(model_path))
    print(f"Loaded in {(time.perf_counter() - t_load):.2f}s")

    sanity_check(model, image_path, args.sizes[0], args.conf, device)

    results = []
    for size in args.sizes:
        print(f"\nBenchmarking imgsz={size}...")
        r = benchmark_size(model, image_path, size, args.conf, device, args.warmup, args.runs)
        results.append(r)
        print(
            f"  mean={r['mean']:.2f}ms  median={r['median']:.2f}ms  "
            f"p95={r['p95']:.2f}ms  min={r['min']:.2f}ms  max={r['max']:.2f}ms"
        )

    budget_ms = 1000.0 / 60.0  # live system streams 60 fps (docs/roadmap.md)
    print_table(results, budget_ms)
    print_csv(results)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
