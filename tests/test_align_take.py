"""align_take: a raw take (H.264 + capture_ns) becomes aligned 60 fps videos."""

import json
from pathlib import Path

import av
import numpy as np
import pytest

from linecaller.core.timebase import take_fps
from linecaller.tools.align_take import align_take, assign_slots

FPS = 60
SLOT = int(1e9 / FPS)
T0 = 1000 * SLOT + SLOT // 2  # slot midpoint
W, H = 64, 48


def gray(k: int) -> int:
    return (k * 8) % 256


def write_raw(take: Path, name: str, capture_ns: list, values: list | None = None) -> None:
    """Raw camera file: frame k is flat gray `values[k]`; sidecar row k = capture_ns[k]."""
    raw = take / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    values = values if values is not None else [gray(k) for k in range(len(capture_ns))]
    h264 = raw / f"{name}.h264"
    if capture_ns:
        out = av.open(str(h264), "w", format="h264")
        stream = out.add_stream("libx264", rate=FPS)
        stream.width, stream.height, stream.pix_fmt = W, H, "yuv420p"
        stream.options = {"g": "30", "bf": "0", "crf": "10"}
        for v in values:
            img = np.full((H, W), v, dtype=np.uint8)
            frame = av.VideoFrame.from_ndarray(img, format="gray").reformat(format="yuv420p")
            for pkt in stream.encode(frame):
                out.mux(pkt)
        for pkt in stream.encode():
            out.mux(pkt)
        out.close()
    else:
        h264.write_bytes(b"")
    rows = ["frame_idx,capture_ns"] + [f"{k},{'' if ns is None else ns}" for k, ns in enumerate(capture_ns)]
    (raw / f"{name}.capture_ns.csv").write_text("\n".join(rows) + "\n")


def decoded_means(path: Path) -> list[float]:
    with av.open(str(path)) as c:
        return [float(f.to_ndarray(format="gray").mean()) for f in c.decode(video=0)]


def sidecar(path: Path) -> list[str]:
    return path.with_suffix(".capture_ns.csv").read_text().splitlines()[1:]


def regular(n: int, offset: int = 0) -> list:
    return [T0 + k * SLOT + offset for k in range(n)]


@pytest.fixture
def take(tmp_path):
    return tmp_path / "2026-12-20" / "10-00-00"


def test_aligned_files_have_equal_length_and_fps(take):
    write_raw(take, "camera_0_A", regular(60))
    write_raw(take, "camera_1_B", regular(60))
    summary = align_take(take)
    a = decoded_means(take / "camera_0_A.mp4")
    b = decoded_means(take / "camera_1_B.mp4")
    assert len(a) == len(b) == 60
    with av.open(str(take / "camera_0_A.mp4")) as c:
        assert c.streams.video[0].average_rate == FPS
    assert summary["cameras"]["camera_0_A"]["gap_pct"] == 0
    assert json.loads((take / "recording_summary.json").read_text()) == summary


def test_gap_becomes_black_frame(take):
    write_raw(take, "camera_0_A", regular(60))
    ns = [n for k, n in enumerate(regular(60)) if k not in (10, 11, 12)]
    write_raw(take, "camera_1_B", ns, values=[200] * len(ns))
    summary = align_take(take)
    means = decoded_means(take / "camera_1_B.mp4")
    assert all(means[i] < 5 for i in (10, 11, 12))
    assert means[9] > 150 and means[13] > 150
    rows = sidecar(take / "camera_1_B.mp4")
    assert rows[10] == "10," and rows[9] == f"9,{T0 + 9 * SLOT}"
    assert summary["cameras"]["camera_1_B"]["gap_pct"] > 0


def test_frame_lands_in_its_slot(take):
    write_raw(take, "camera_0_A", regular(60))
    write_raw(take, "camera_1_B", regular(60, offset=7_000_000))
    align_take(take)
    a = decoded_means(take / "camera_0_A.mp4")
    b = decoded_means(take / "camera_1_B.mp4")
    assert len(a) == len(b)
    assert all(abs(x - y) <= 6 for x, y in zip(a, b))


def test_duplicate_capture_ns_used_once(take):
    ns = regular(60)
    ns[5] = ns[4]
    write_raw(take, "camera_0_A", ns)
    summary = align_take(take)
    used = [r.split(",")[1] for r in sidecar(take / "camera_0_A.mp4") if r.split(",")[1]]
    assert len(used) == len(set(used)) == 59
    assert summary["cameras"]["camera_0_A"]["placed"] == 59


def test_camera_without_frames_is_skipped(take):
    write_raw(take, "camera_0_A", regular(60))
    write_raw(take, "camera_1_B", [])
    summary = align_take(take)
    assert (take / "camera_0_A.mp4").exists()
    assert not (take / "camera_1_B.mp4").exists()
    assert summary["cameras"]["camera_1_B"]["frames"] == 0


def test_frames_without_capture_ns_are_reported(take):
    write_raw(take, "camera_0_A", regular(60))
    write_raw(take, "camera_1_B", [None] * 60)
    summary = align_take(take)
    assert not (take / "camera_1_B.mp4").exists()
    assert summary["cameras"]["camera_1_B"]["missing_capture_ns"] == 60


def test_output_readable_by_process_take(take):
    write_raw(take, "camera_0_A", regular(60))
    write_raw(take, "camera_1_B", regular(60))
    align_take(take)
    assert take_fps(take) == 60


def test_assign_slots_matches_grid_rule():
    # Slot midpoints at T0 + k*SLOT; within half a slot, nearest wins, each used once.
    slot0 = T0 - SLOT // 2
    ns = [T0, T0 + 1, T0 + SLOT + SLOT // 2 + 1, T0 + 3 * SLOT]
    assert assign_slots(ns, slot0, 4, SLOT) == [0, None, 2, 3]
