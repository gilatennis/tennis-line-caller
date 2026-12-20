"""Turn a raw take into aligned per-camera videos.

Recording saves each camera's H.264 as received, in `<take>/raw/`:
`camera_{id}_{pos}.h264` plus `camera_{id}_{pos}.capture_ns.csv` (one row per
frame: frame_idx,capture_ns,size). This places every frame on a 1/fps capture-time grid shared by all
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


def read_sidecar(path: Path, fps: float = 60.0) -> tuple[list[Optional[int]], list[int]]:
    """(capture_ns, AU size in bytes) per raw frame; capture_ns None where unknown.

    A last line cut off by a kill (no newline) is dropped; reading stops at a
    line that does not parse. A capture_ns far from the camera's median (a
    clock jump) is treated as unknown, so one bad value cannot stretch the grid.
    """
    if not path.exists():
        return [], []
    text = path.read_text()
    lines = text.split("\n")[1:]
    if not text.endswith("\n") and lines:
        lines = lines[:-1]
    stamps: list[Optional[int]] = []
    sizes: list[int] = []
    for line in lines:
        parts = line.split(",")
        if len(parts) != 3:
            break
        try:
            stamps.append(int(parts[1]) if parts[1].strip() else None)
            sizes.append(int(parts[2]))
        except ValueError:
            break
    known = sorted(ns for ns in stamps if ns is not None)
    if known:
        median = known[len(known) // 2]
        limit = int((len(stamps) / fps + 10) * 1e9)
        stamps = [ns if ns is not None and abs(ns - median) <= limit else None for ns in stamps]
    return stamps, sizes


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


def _decoded(h264: Path, sizes: list[int]):
    """Yield (raw frame index, frame), decoding the file AU by AU.

    Each AU is a packet tagged with its index, so a damaged AU that fails to
    decode costs only its own frame and never shifts the later ones.
    """
    ctx = av.CodecContext.create("h264", "r")
    ctx.thread_count = 1
    with open(h264, "rb") as f:
        for k, size in enumerate(sizes):
            data = f.read(size)
            if len(data) < size or size == 0:
                break
            packet = av.Packet(data)
            packet.pts = k
            try:
                for frame in ctx.decode(packet):
                    yield frame.pts, frame
            except av.error.FFmpegError:
                continue
    try:
        for frame in ctx.decode(None):
            yield frame.pts, frame
    except av.error.FFmpegError:
        return


def _first_size(h264: Path, sizes: list[int]) -> Optional[tuple[int, int]]:
    for _, frame in _decoded(h264, sizes):
        return frame.width, frame.height
    return None


def _write_camera(
    h264: Path, sizes: list[int], out_path: Path, slots: list[Optional[int]], fps: float, size: tuple[int, int]
) -> list[bool]:
    """Encode the aligned video; return, per slot, whether a real frame filled it."""
    width, height = size
    out = av.open(str(out_path), "w")
    rate = Fraction(fps).limit_denominator(1001)
    stream = out.add_stream("libx264", rate=rate)
    stream.codec_context.time_base = 1 / rate
    stream.width, stream.height, stream.pix_fmt = width, height, "yuv420p"
    stream.options = {"crf": "18", "preset": "veryfast"}
    black = av.VideoFrame.from_ndarray(np.zeros((height, width), np.uint8), format="gray").reformat(format="yuv420p")

    filled: list[bool] = []
    frames = _decoded(h264, sizes)
    current = None  # (index, frame) of the newest decoded frame
    for k, want in enumerate(slots):
        frame = black
        if want is not None:
            # Decode forward, one frame at a time, to the wanted raw frame.
            while True:
                if current is not None and current[0] >= want:
                    break
                current = next(frames, None)
                if current is None:
                    break
            if current is not None and current[0] == want:
                frame = current[1].reformat(width=width, height=height, format="yuv420p")
        # A wanted frame behind the decoder (clock stepped back), or one that did
        # not decode, stays black.
        filled.append(frame is not black)
        frame.pts = k
        frame.time_base = 1 / rate
        for pkt in stream.encode(frame):
            out.mux(pkt)
    for pkt in stream.encode():
        out.mux(pkt)
    out.close()
    return filled


def align_take(take_dir: Path, fps: float = 60.0) -> dict:
    take_dir = Path(take_dir)
    raw_dir = take_dir / "raw"
    slot_ns = int(1e9 / fps)
    cams = {}
    for h264 in sorted(raw_dir.glob("camera_*.h264")):
        name = h264.stem
        cams[name] = (h264, *read_sidecar(raw_dir / f"{name}.capture_ns.csv", fps))

    known = [ns for _, rows, _ in cams.values() for ns in rows if ns is not None]
    summary: dict = {"fps": fps, "slots": 0, "cameras": {}}
    if not known:
        print(f"no frames with capture_ns in {raw_dir}", file=sys.stderr)
        for name, (_, rows, _) in cams.items():
            summary["cameras"][name] = _cam_summary(len(rows), len(rows), 0, 0, fps)
        _write_summary(take_dir, summary)
        return summary

    slot0 = (min(known) // slot_ns) * slot_ns
    n_slots = max(known) // slot_ns - slot0 // slot_ns + 1
    summary["slots"] = n_slots

    for name, (h264, rows, sizes) in cams.items():
        missing = sum(1 for ns in rows if ns is None)
        size = _first_size(h264, sizes) if rows else None
        if size is None or missing == len(rows):
            reason = "no frames" if not rows or size is None else "no capture_ns"
            print(f"{name}: skipped ({reason})")
            summary["cameras"][name] = _cam_summary(len(rows), missing, 0, n_slots, fps)
            continue
        slots = assign_slots(rows, slot0, n_slots, slot_ns)
        out_path = take_dir / f"{name}.mp4"
        filled = _write_camera(h264, sizes, out_path, slots, fps, size)
        placed = sum(filled)
        with open(take_dir / f"{name}.capture_ns.csv", "w") as f:
            f.write("frame_idx,capture_ns\n")
            for k, (idx, ok) in enumerate(zip(slots, filled)):
                f.write(f"{k},{rows[idx] if ok and idx is not None else ''}\n")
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
