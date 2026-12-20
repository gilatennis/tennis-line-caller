"""Turn a raw take into aligned per-camera videos.

Recording saves each camera's H.264 as received, in `<take>/raw/`:
`camera_{id}_{pos}.h264` plus `camera_{id}_{pos}.capture_ns.csv` (one row per
frame). This places every frame on a 1/fps capture-time grid shared by all
cameras, using the live grid synchronizer's rule (slots on multiples of
int(1e9/fps); a frame fills the slot whose middle is nearest, within half a
slot; each frame used at most once), and writes `<take>/camera_{id}_{pos}.mp4`
(libx264, CRF 18) with a black frame for each empty slot, plus the usual
`<video>.capture_ns.csv` sidecar. Frame i is then the same instant in every
camera, as the offline pipeline expects. A per-camera summary goes to
`<take>/recording_summary.json`.

    python -m linecaller.tools.align_take recordings/2026-12-20/10-00-00
"""

import argparse
import json
import sys
from fractions import Fraction
from pathlib import Path
from typing import Optional

import av
import numpy as np

GAP_WARN_PCT = 10.0


def read_sidecar(path: Path) -> list[Optional[int]]:
    """capture_ns per raw frame (None where the row is empty)."""
    out: list[Optional[int]] = []
    if not path.exists():
        return out
    for line in path.read_text().splitlines()[1:]:
        _, _, value = line.partition(",")
        value = value.strip()
        out.append(int(value) if value else None)
    return out


def assign_slots(capture_ns: list[Optional[int]], slot0_ns: int, n_slots: int, slot_ns: int) -> list[Optional[int]]:
    """For each slot, the index into `capture_ns` of the frame that fills it, or None.

    Same rule as TimestampGridSynchronizer, in one linear pass.
    """
    half = slot_ns // 2
    order = sorted((ns, i) for i, ns in enumerate(capture_ns) if ns is not None)
    used = [False] * len(order)
    out: list[Optional[int]] = []
    start = 0
    for k in range(n_slots):
        target = slot0_ns + k * slot_ns + half
        while start < len(order) and order[start][0] < target - half:
            start += 1
        best = None
        j = start
        while j < len(order) and order[j][0] <= target + half:
            if not used[j] and (best is None or abs(order[j][0] - target) < abs(order[best][0] - target)):
                best = j
            j += 1
        if best is None:
            out.append(None)
        else:
            used[best] = True
            out.append(order[best][1])
    return out


def _first_size(h264: Path) -> Optional[tuple[int, int]]:
    try:
        with av.open(str(h264), format="h264") as c:
            for frame in c.decode(video=0):
                return frame.width, frame.height
    except (av.error.FFmpegError, OSError):
        return None
    return None


def _write_camera(h264: Path, out_path: Path, slots: list[Optional[int]], fps: float, size: tuple[int, int]) -> int:
    """Encode the aligned video. Returns the number of slots filled with a real frame."""
    width, height = size
    out = av.open(str(out_path), "w")
    rate = Fraction(fps).limit_denominator(1001)
    stream = out.add_stream("libx264", rate=rate)
    stream.codec_context.time_base = 1 / rate
    stream.width, stream.height, stream.pix_fmt = width, height, "yuv420p"
    stream.options = {"crf": "18", "preset": "veryfast"}
    black = av.VideoFrame.from_ndarray(np.zeros((height, width), np.uint8), format="gray").reformat(format="yuv420p")

    placed = 0
    with av.open(str(h264), format="h264") as src:
        frames = src.decode(video=0)
        index, current = -1, None
        for k, want in enumerate(slots):
            frame = black
            if want is not None and want > index:
                # Decode forward, one frame at a time, to the wanted raw frame.
                while index < want:
                    current = next(frames, None)
                    if current is None:
                        break
                    index += 1
                if current is not None and index == want:
                    frame = current.reformat(width=width, height=height, format="yuv420p")
                    placed += 1
            # A wanted frame behind the decoder (clock stepped back) stays black.
            frame.pts = k
            frame.time_base = 1 / rate
            for pkt in stream.encode(frame):
                out.mux(pkt)
    for pkt in stream.encode():
        out.mux(pkt)
    out.close()
    return placed


def align_take(take_dir: Path, fps: float = 60.0) -> dict:
    take_dir = Path(take_dir)
    raw_dir = take_dir / "raw"
    slot_ns = int(1e9 / fps)
    cams = {}
    for h264 in sorted(raw_dir.glob("camera_*.h264")):
        name = h264.stem
        cams[name] = (h264, read_sidecar(raw_dir / f"{name}.capture_ns.csv"))

    known = [ns for _, rows in cams.values() for ns in rows if ns is not None]
    summary: dict = {"fps": fps, "slots": 0, "cameras": {}}
    if not known:
        print(f"no frames with capture_ns in {raw_dir}", file=sys.stderr)
        for name, (_, rows) in cams.items():
            summary["cameras"][name] = _cam_summary(len(rows), len(rows), 0, 0, fps)
        _write_summary(take_dir, summary)
        return summary

    slot0 = (min(known) // slot_ns) * slot_ns
    n_slots = max(known) // slot_ns - slot0 // slot_ns + 1
    summary["slots"] = n_slots

    for name, (h264, rows) in cams.items():
        missing = sum(1 for ns in rows if ns is None)
        size = _first_size(h264) if rows else None
        if size is None or missing == len(rows):
            reason = "no frames" if not rows or size is None else "no capture_ns"
            print(f"{name}: skipped ({reason})")
            summary["cameras"][name] = _cam_summary(len(rows), missing, 0, n_slots, fps)
            continue
        slots = assign_slots(rows, slot0, n_slots, slot_ns)
        out_path = take_dir / f"{name}.mp4"
        placed = _write_camera(h264, out_path, slots, fps, size)
        with open(take_dir / f"{name}.capture_ns.csv", "w") as f:
            f.write("frame_idx,capture_ns\n")
            for k, idx in enumerate(slots):
                f.write(f"{k},{'' if idx is None else rows[idx]}\n")
        s = _cam_summary(len(rows), missing, placed, n_slots, fps)
        summary["cameras"][name] = s
        warn = "  WARNING" if s["gap_pct"] > GAP_WARN_PCT else ""
        print(f"{name}: {len(rows)} frames, {s['achieved_fps']:.1f} fps, {s['gap_pct']:.1f}% gaps{warn}")

    _write_summary(take_dir, summary)
    return summary


def _cam_summary(frames: int, missing: int, placed: int, slots: int, fps: float) -> dict:
    return {
        "frames": frames,
        "missing_capture_ns": missing,
        "placed": placed,
        "slots": slots,
        "gap_pct": round(100.0 * (slots - placed) / slots, 2) if slots else 100.0,
        "achieved_fps": round(fps * placed / slots, 2) if slots else 0.0,
    }


def _write_summary(take_dir: Path, summary: dict) -> None:
    (take_dir / "recording_summary.json").write_text(json.dumps(summary, indent=2) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("take_dir", type=Path)
    parser.add_argument("--fps", type=float, default=60.0)
    args = parser.parse_args()
    align_take(args.take_dir, args.fps)


if __name__ == "__main__":
    main()
