#!/usr/bin/env python3
"""
Test ball detection preprocessing on recorded sessions.

4 preprocessing variants tested at 3 confidence thresholds.
Compares: none (raw), CLAHE, unsharp mask, CLAHE+unsharp.

Usage:
  python scripts/test_preprocessing.py \
    --session-date 2026-05-19 \
    --session-time 14-57-54 \
    --camera 0 \
    --frame 100

Controls:
  .           Next frame
  ,           Previous frame
  + / =       Skip +10 frames
  - / _       Skip -10 frames
  1 / 2 / 3   Switch confidence threshold (0.15 / 0.25 / 0.45)
  q / ESC     Quit
"""

import argparse
import sys
import time
from pathlib import Path
from typing import Optional

import cv2
import numpy as np
import torch
from ultralytics import YOLO

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_MODEL = str(PROJECT_ROOT / "models" / "ball_detection" / "weights" / "best.pt")

CELL_W = 640
CELL_H = 360


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Test preprocessing variants on recorded tennis sessions")
    parser.add_argument(
        "--session-date",
        required=True,
        help="Session date (e.g. 2026-05-19)",
    )
    parser.add_argument(
        "--session-time",
        required=True,
        help="Session time (e.g. 14-57-54)",
    )
    parser.add_argument(
        "--camera",
        type=int,
        default=0,
        help="Camera ID (default: 0 = BASELINE_NEAR)",
    )
    parser.add_argument(
        "--frame",
        type=int,
        default=100,
        help="Starting frame index (default: 100)",
    )
    parser.add_argument(
        "--model",
        type=str,
        default=DEFAULT_MODEL,
        help="Path to YOLO model weights",
    )
    parser.add_argument(
        "--variant",
        type=str,
        nargs="+",
        default=None,
        choices=["none", "clahe", "unsharp", "clahe+unsharp"],
        help="Variants to display (space-separated). Default: all 4 in 2x2 grid. "
        "1 variant = full-res, 2 = side-by-side, 3-4 = grid.",
    )
    parser.add_argument(
        "--conf",
        type=float,
        default=None,
        help="Lock confidence threshold (disables 1/2/3 keys). Use with --variant.",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help="Run without GUI — print stats only",
    )
    parser.add_argument(
        "--num-frames",
        type=int,
        default=1,
        help="Number of frames to process in headless mode (default: 1)",
    )
    return parser.parse_args()


def resolve_video_path(session_date: str, session_time: str, camera_id: int) -> Path:
    session_dir = Path("recordings") / session_date / session_time
    if not session_dir.exists():
        print(f"Error: session directory not found: {session_dir}")
        sys.exit(1)
    candidates = sorted(session_dir.glob(f"camera_{camera_id}_*.mp4"))
    if not candidates:
        print(f"Error: no video for camera {camera_id} in {session_dir}")
        print("Available:")
        for f in sorted(session_dir.glob("camera_*.mp4")):
            print(f"  {f.name}")
        sys.exit(1)
    return candidates[0]


def load_frame(video_path: str, frame_idx: int) -> Optional[np.ndarray]:
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        return None
    cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
    ret, frame = cap.read()
    cap.release()
    return frame if ret else None


def get_video_info(video_path: str) -> tuple[int, float]:
    cap = cv2.VideoCapture(video_path)
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    fps = cap.get(cv2.CAP_PROP_FPS)
    cap.release()
    return total, fps


def clahe_preprocess(frame: np.ndarray, clip_limit: float = 2.0) -> np.ndarray:
    if len(frame.shape) == 3:
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    else:
        gray = frame
    clahe = cv2.createCLAHE(clipLimit=clip_limit, tileGridSize=(8, 8))
    equalized = clahe.apply(gray)
    return cv2.cvtColor(equalized, cv2.COLOR_GRAY2BGR)


def unsharp_preprocess(frame: np.ndarray, sigma: float = 3.0, strength: float = 1.5) -> np.ndarray:
    blurred = cv2.GaussianBlur(frame, (0, 0), sigma)
    return cv2.addWeighted(frame, 1.0 + strength, blurred, -strength, 0)


def clahe_unsharp(frame: np.ndarray) -> np.ndarray:
    return unsharp_preprocess(clahe_preprocess(frame))


PREPROCESSORS = {
    "none": lambda f: f,
    "clahe": clahe_preprocess,
    "unsharp": lambda f: unsharp_preprocess(f),
    "clahe+unsharp": clahe_unsharp,
}

VARIANT_NAMES = ["none", "clahe", "unsharp", "clahe+unsharp"]
CONF_THRESHOLDS = [0.15, 0.25, 0.45]


def detect(
    model: YOLO,
    frame: np.ndarray,
    conf: float,
    iou: float = 0.45,
    imgsz: int = 1280,
    device: str = "cpu",
) -> list[tuple[list[float], float]]:
    results = model(frame, conf=conf, iou=iou, imgsz=imgsz, device=device, verbose=False)
    dets = []
    for r in results:
        if r.boxes is not None:
            for box, c in zip(r.boxes.xyxy.tolist(), r.boxes.conf.tolist()):
                dets.append((list(box), float(c)))
    return dets


def draw_detections(frame: np.ndarray, dets: list, color=(0, 255, 0)) -> np.ndarray:
    annotated = frame.copy()
    for box, conf_val in dets:
        x1, y1, x2, y2 = map(int, box)
        cv2.rectangle(annotated, (x1, y1), (x2, y2), color, 2)
        label = f"{conf_val:.2f}"
        cv2.putText(annotated, label, (x1, y1 - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.4, color, 1)
    return annotated


def draw_text_block(
    img: np.ndarray,
    lines: list[str],
    xy: tuple[int, int],
    font_scale: float = 0.45,
    thickness: int = 1,
    fg=(255, 255, 255),
    bg=(0, 0, 0),
) -> None:
    x, y = xy
    for i, line in enumerate(lines):
        y_pos = y + i * 18
        (tw, th), _ = cv2.getTextSize(line, cv2.FONT_HERSHEY_SIMPLEX, font_scale, thickness)
        cv2.rectangle(img, (x, y_pos - th - 2), (x + tw + 4, y_pos + 2), bg, -1)
        cv2.putText(img, line, (x + 2, y_pos), cv2.FONT_HERSHEY_SIMPLEX, font_scale, fg, thickness)


def build_dynamic_grid(
    display_variants: list[str],
    variants: list[np.ndarray],
    dets_by_name: dict[tuple[str, float], list],
    conf: float,
    cell_w: int = 640,
    cell_h: int = 360,
) -> np.ndarray:
    n = len(display_variants)
    if n == 2:
        cols, rows = 1, 2
        cw, ch = 640, 360
    else:
        cols = min(n, 2)
        rows = (n + cols - 1) // cols
        cw, ch = cell_w, cell_h

    var_map = {name: i for i, name in enumerate(VARIANT_NAMES)}

    canvas = np.zeros((ch * rows, cw * cols, 3), dtype=np.uint8)
    for idx, name in enumerate(display_variants):
        r = idx // cols
        c = idx % cols
        vi = var_map[name]
        src = draw_detections(variants[vi].copy(), dets_by_name.get((name, conf), []))
        src_h, src_w = src.shape[:2]
        scale = min(cw / src_w, ch / src_h)
        fit_w = int(src_w * scale)
        fit_h = int(src_h * scale)
        resized = cv2.resize(src, (fit_w, fit_h))
        cell = np.zeros((ch, cw, 3), dtype=np.uint8)
        ox = (cw - fit_w) // 2
        oy = (ch - fit_h) // 2
        cell[oy : oy + fit_h, ox : ox + fit_w] = resized
        n_dets = len(dets_by_name.get((name, conf), []))
        lines = [f"{name}", f"conf={conf:.2f}  dets={n_dets}"]
        draw_text_block(cell, lines, (5, 5))
        canvas[r * ch : (r + 1) * ch, c * cw : (c + 1) * cw] = cell
    return canvas


def print_stats_table(frame_idx: int, all_results: dict) -> None:
    print(f"\n--- Frame {frame_idx} ---")
    print(f"{'Variant':<15} {'Conf':<6} {'Dets':<5} {'MaxConf':<8} {'Confs'}")
    print("-" * 60)
    for variant in VARIANT_NAMES:
        for conf in CONF_THRESHOLDS:
            dets = all_results.get((variant, conf), [])
            max_conf = max((d[1] for d in dets), default=0)
            confs_str = ", ".join(f"{d[1]:.4f}" for d in dets) if dets else "-"
            print(f"{variant:<15} {conf:<6.2f} {len(dets):<5} {max_conf:<8.4f} {confs_str}")


def process_frame(model: YOLO, frame: np.ndarray, device: str) -> tuple[list[np.ndarray], dict]:
    variants = []
    all_results: dict = {}
    for name in VARIANT_NAMES:
        processed = PREPROCESSORS[name](frame.copy())
        variants.append(processed)
        for c in CONF_THRESHOLDS:
            all_results[(name, c)] = detect(model, processed.copy(), c, device=device)
    return variants, all_results


def run_headless(
    video_path: str,
    model: YOLO,
    start_frame: int,
    num_frames: int,
    total_frames: int,
    device: str,
) -> None:
    summaries: dict = {}
    for name in VARIANT_NAMES:
        for c in CONF_THRESHOLDS:
            summaries[(name, c)] = {"total_dets": 0, "frames_with_dets": 0}

    end_frame = min(start_frame + num_frames, total_frames)
    for frame_idx in range(start_frame, end_frame):
        frame = load_frame(video_path, frame_idx)
        if frame is None:
            print(f"Warning: could not read frame {frame_idx}, skipping")
            continue

        _, all_results = process_frame(model, frame, device)
        print_stats_table(frame_idx, all_results)

        for key in summaries:
            dets = all_results.get(key, [])
            summaries[key]["total_dets"] += len(dets)
            if dets:
                summaries[key]["frames_with_dets"] += 1

    processed = end_frame - start_frame
    print(f"\n{'=' * 60}")
    print(f"SUMMARY: frames {start_frame}-{end_frame - 1} ({processed} frames)")
    print(f"{'=' * 60}")
    print(f"{'Variant':<15} {'Conf':<6} {'TotalDets':<10} {'FramesWith':<11} {'AvgDet/Frame':<12}")
    print("-" * 55)
    for name in VARIANT_NAMES:
        for c in CONF_THRESHOLDS:
            s = summaries[(name, c)]
            avg = s["total_dets"] / max(processed, 1)
            print(f"{name:<15} {c:<6.2f} {s['total_dets']:<10} {s['frames_with_dets']:<11} {avg:<12.2f}")


def run_interactive(
    video_path: str,
    model: YOLO,
    start_frame: int,
    total_frames: int,
    device: str,
    display_variants: Optional[list[str]] = None,
    conf_override: Optional[float] = None,
) -> None:
    current_frame = start_frame
    conf_locked = conf_override is not None
    conf = conf_override if conf_locked else CONF_THRESHOLDS[1]
    conf_idx = CONF_THRESHOLDS.index(conf_override) if conf_override is not None else 1

    dvs = display_variants or VARIANT_NAMES
    n_variants = len(dvs)

    if n_variants == 1:
        help_text = "./+=forward, ,/-=back, q=quit"
        win_w, win_h = 1280, 720
    elif n_variants == 2:
        help_text = "1/2/3=conf, ./+=forward, ,/-=back, q=quit"
        win_w, win_h = 640, 720
    else:
        help_text = "1/2/3=conf, ./+=forward, ,/-=back, q=quit"
        cols = min(n_variants, 2)
        rows = (n_variants + cols - 1) // cols
        win_w, win_h = CELL_W * cols, CELL_H * rows

    window_name = f"Preprocessing Comparison ({help_text})"
    cv2.namedWindow(window_name, cv2.WINDOW_NORMAL | cv2.WINDOW_FREERATIO)
    cv2.resizeWindow(window_name, win_w, win_h)

    while True:
        frame = load_frame(video_path, current_frame)
        if frame is None:
            print(f"Error: could not read frame {current_frame}")
            current_frame = max(0, current_frame - 1)
            continue

        variants, all_results = process_frame(model, frame, device)
        print_stats_table(current_frame, all_results)

        if n_variants == 1:
            name = dvs[0]
            var_idx = VARIANT_NAMES.index(name)
            display_frame = draw_detections(variants[var_idx], all_results[(name, conf)])
            display_frame = cv2.resize(display_frame, (1280, 720))
            title = f"Frame {current_frame}/{total_frames}  {name}  conf={conf:.2f}"
        else:
            display_frame = build_dynamic_grid(dvs, variants, all_results, conf, CELL_W, CELL_H)
            title = f"Frame {current_frame}/{total_frames}  conf={conf:.2f} (1/2/3 to change)"

        cv2.setWindowTitle(window_name, title)
        cv2.imshow(window_name, display_frame)

        key = cv2.waitKey(0) & 0xFF

        if key == ord("q") or key == 27:
            break
        elif key == ord("."):
            if current_frame < total_frames - 1:
                current_frame += 1
        elif key == ord(","):
            if current_frame > 0:
                current_frame -= 1
        elif key in (ord("+"), ord("=")):
            current_frame = min(current_frame + 10, total_frames - 1)
        elif key in (ord("-"), ord("_")):
            current_frame = max(current_frame - 10, 0)
        elif key == ord("1"):
            if not conf_locked:
                conf_idx = 0
                conf = CONF_THRESHOLDS[conf_idx]
        elif key == ord("2"):
            if not conf_locked:
                conf_idx = 1
                conf = CONF_THRESHOLDS[conf_idx]
        elif key == ord("3"):
            if not conf_locked:
                conf_idx = 2
                conf = CONF_THRESHOLDS[conf_idx]

    cv2.destroyAllWindows()


def main():
    args = parse_args()

    video_path = resolve_video_path(args.session_date, args.session_time, args.camera)
    model_path = Path(args.model)
    if not model_path.exists():
        print(f"Error: model not found: {model_path}")
        sys.exit(1)

    total_frames, video_fps = get_video_info(str(video_path))
    print(f"Video: {video_path.name}  {total_frames} frames @ {video_fps:.1f} fps")
    print(f"Model: {model_path}")

    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"Device: {device}")
    model = YOLO(str(model_path))

    start_frame = max(0, min(args.frame, total_frames - 1))

    if args.headless:
        run_headless(str(video_path), model, start_frame, args.num_frames, total_frames, device)
    else:
        run_interactive(
            str(video_path),
            model,
            start_frame,
            total_frames,
            device,
            display_variants=args.variant,
            conf_override=args.conf,
        )

    print("Done.")


if __name__ == "__main__":
    main()
