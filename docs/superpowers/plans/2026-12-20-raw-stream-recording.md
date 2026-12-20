# Record the H.264 stream directly — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Recording saves each camera's received H.264 untouched (no decode, no re-encode), and a short offline step turns a take into today's aligned files, so everything downstream works unchanged.

**Architecture:** Each receiver gets a second GStreamer branch after `rtph264depay` (`tee → queue → h264parse → appsink`) that hands whole access units (AUs) to a small Python `RawStreamWriter`, which appends them to `raw/camera_{id}_{pos}.h264` and writes a `capture_ns` row per AU from the existing SEI probe (exact pts match, no fallback). After stop, `align_take` places the frames on the same 1/60 s grid the live synchronizer uses (reusing `TimestampGridSynchronizer` offline) and writes the aligned `camera_{id}_{pos}.mp4` + `.capture_ns.csv` with PyAV/libx264 (CRF 18), black frames for gaps. On the Pi, the timestamp packet (SEI) goes out next to the encoded packet it belongs to.

**Tech Stack:** Python 3.11, GStreamer (PyGObject), PyAV 16 (`av`, libx264), OpenCV; C++17 `cameras_cpp` (libav, uvgRTP).

**Spec:** this conversation + `docs/superpowers/specs/2026-12-20-recording-path-audit.md` (R1–R6, T1, T2).

## Global Constraints

- Aligned output must match today's format exactly: `<take>/camera_{id}_{POSITION}.mp4` at the grid rate (60 fps), frame i = same slot in every camera, black frame for a missing slot, `<video>.capture_ns.csv` with header `frame_idx,capture_ns` and empty `capture_ns` for a missing slot.
- Raw files live in `<take>/raw/` so nothing that globs `camera_*.mp4` sees them.
- Slot rule is the live one: slot = 1/stream fps, a frame fills the slot whose midpoint is nearest, within half a slot, used at most once (`TimestampGridSynchronizer`).
- Recording never re-encodes and never drops an AU on purpose; a live-view slowdown must not affect recording.
- No timestamp fallback when recording: an AU whose pts has no SEI entry gets an empty `capture_ns` and is counted.
- Works on Linux (this box) and macOS M1 Pro: only `av`, GStreamer core/good/bad (`h264parse`), and libav plugins.
- Smallest change that works; no new tools beyond `align_take`.

## Review Focus

- Recording starts mid-GOP: the file must start at the first keyframe (with SPS/PPS), else the first 0.5 s is undecodable → Task 2 test `test_waits_for_keyframe`.
- Process killed during a take (double Ctrl-C, crash): raw `.h264` and sidecar must be usable up to the kill → Task 2 test `test_sidecar_flushed_without_close`.
- A camera never sends a frame, or sends none with SEI (old firmware): take still aligns for the other cameras and the summary says why → Task 3 tests `test_camera_without_frames_is_skipped`, `test_frames_without_capture_ns_are_reported`.
- Duplicate or backwards `capture_ns` (clock step on a Pi): align must not crash or reuse a frame → Task 3 test `test_duplicate_capture_ns_used_once`.
- Long take (10 min × 6 cams): align must stream frames, never hold a whole camera in memory → Task 3 decodes and writes one frame at a time (reviewer checks; no test).

---

### Task 1: Pi sends each SEI next to its own encoded frame

**Files:**
- Create: `cameras_cpp/src/pending_timestamps.h`, `cameras_cpp/src/pending_timestamps.cpp`, `cameras_cpp/tests/pending_timestamps_test.cpp`
- Modify: `cameras_cpp/src/stream_session.cpp:128-135`, `cameras_cpp/src/stream_session.h`, `cameras_cpp/CMakeLists.txt` (add source + test like `frame_rate_check_test`)

**Interfaces:**
- Produces: `class PendingTimestamps { void put(int64_t pts, uint64_t capture_ns); std::optional<uint64_t> take(int64_t pts); }` (bounded to 64 entries, oldest evicted).

- [ ] Step 1: tests in `pending_timestamps_test.cpp`: `test_take_returns_put_value` (put(900,123) → take(900)==123, second take empty); `test_unknown_pts_is_empty`; `test_bounded_evicts_oldest` (put 65 → first pts gone).
- [ ] Step 2: build + run tests, expect FAIL (not defined). Run: `cmake --build cameras_cpp/build && ctest --test-dir cameras_cpp/build`
- [ ] Step 3: implement `PendingTimestamps`; in `processFrame` call `pending_.put(pts, capture_ns)` before `encode`, and in the receive loop send `sendSei(*pending_.take(pkt->pts), pkt->pts)` immediately before `sendEncodedPacket(pkt)` (skip the SEI if `take` is empty). Remove the SEI send before `encode`.
- [ ] Step 4: build + ctest pass; cross-build for the Pi as in `docs/pi-setup.md`.
- [ ] Step 5: commit `feat(cameras_cpp): send capture SEI with its encoded frame`.

### Task 2: `RawStreamWriter` and the record branch in the receiver

**Files:**
- Create: `linecaller/live/raw_recorder.py`
- Modify: `linecaller/live/stream_receiver.py:135-166` (pipeline + record appsink), `linecaller/live/sei_timestamp.py` (add exact lookup)
- Test: `tests/test_raw_recorder.py`

**Interfaces:**
- Produces: `CaptureTimestampExtractor.capture_ns_exact(pts) -> Optional[int]` (no fallback).
- Produces: `RawStreamWriter(h264_path: Path, sidecar_path: Path, lookup: Callable[[Optional[int]], Optional[int]], flush_every: int = 60)`; `write_au(data: bytes, pts: Optional[int], keyframe: bool) -> None`; `close() -> RawStats`; `RawStats` dataclass `(frames: int, skipped_before_keyframe: int, missing_capture_ns: int, first_capture_ns: Optional[int], last_capture_ns: Optional[int])`.
- Produces: `CameraStreamReceiver.start_recording(h264_path: Path, sidecar_path: Path) -> None`, `stop_recording() -> RawStats`.

- [ ] Step 1: tests in `tests/test_raw_recorder.py` (pure Python, no GStreamer): `test_waits_for_keyframe` (delta, delta, key, delta → file bytes == key+delta, `skipped_before_keyframe == 2`); `test_sidecar_rows_use_exact_pts` (lookup {10:1000, 20:2000}; AUs pts 10, 15, 20 → rows `0,1000`, `1,`, `2,2000`, `missing_capture_ns == 1`); `test_sidecar_flushed_without_close` (flush_every=2, write 2 AUs, read sidecar from disk before close → 2 rows); `test_extractor_exact_has_no_fallback` (after one SEI, `capture_ns_exact(other_pts) is None`).
- [ ] Step 2: run `pytest tests/test_raw_recorder.py -v`, expect FAIL (module missing).
- [ ] Step 3: implement `RawStreamWriter` (opens both files on first keyframe, sidecar header `frame_idx,capture_ns`, flushes both every `flush_every` AUs) and `capture_ns_exact`. In `_build_pipeline` insert `tee name=t` after `depay`; display branch unchanged (`t. ! queue ! avdec_h264 ! …`); record branch `t. ! queue max-size-buffers=0 max-size-time=0 max-size-bytes=0 ! h264parse config-interval=-1 ! video/x-h264,stream-format=byte-stream,alignment=au ! appsink name=rec emit-signals=true sync=false drop=false`. The `rec` callback calls the writer when one is set (keyframe = not `Gst.BufferFlags.DELTA_UNIT`), else discards; writer set/cleared under a lock by `start_recording` / `stop_recording`.
- [ ] Step 4: `pytest tests/test_raw_recorder.py -v` passes; full `pytest -q` passes.
- [ ] Step 5: commit `feat(live): record raw H.264 per camera with exact capture_ns`.

### Task 3: `align_take` — raw take to today's aligned files

**Files:**
- Create: `linecaller/tools/align_take.py`
- Modify: `pyproject.toml` (add `av>=12` to dependencies)
- Test: `tests/test_align_take.py`

**Interfaces:**
- Consumes: raw layout from Task 2; `TimestampGridSynchronizer(slot_duration_ns, wall_clock=False)` and its `on_frame` / `flush` (feed lightweight objects with `camera_id`, `capture_ns`, `data=<frame index>`).
- Produces: `align_take(take_dir: Path, fps: float = 60.0) -> dict` (summary also written to `<take>/recording_summary.json`: per camera `frames`, `missing_capture_ns`, `slots`, `gap_pct`, `achieved_fps`); CLI `python -m linecaller.tools.align_take <take_dir> [--fps 60]`.

- [ ] Step 1: tests build a raw take in `tmp_path` with PyAV (libx264, keyframe every 30) where frame k is a flat gray of value `(k*8) % 256`, plus sidecars: `test_aligned_files_have_equal_length_and_fps` (2 cams, 60 frames each → both mp4s same frame count, fps 60); `test_gap_becomes_black_frame` (cam 1 sidecar skips 3 slots → those indices mean < 5, sidecar rows empty, `gap_pct` > 0); `test_frame_lands_in_its_slot` (cam 1 offset +7 ms → decoded frame i gray level matches cam 0 frame i ± CRF tolerance 6); `test_duplicate_capture_ns_used_once`; `test_camera_without_frames_is_skipped` (empty raw file → no mp4 for it, summary `frames == 0`); `test_frames_without_capture_ns_are_reported` (all rows empty → camera skipped, `missing_capture_ns == 60`); `test_output_readable_by_process_take` (`linecaller.core.timebase.take_fps(take) == 60`).
- [ ] Step 2: run `pytest tests/test_align_take.py -v`, expect FAIL.
- [ ] Step 3: implement: read sidecars, feed the grid, `flush()` for groups; per camera decode the raw file with PyAV in order, encode `libx264` CRF 18 preset `veryfast` at the grid rate, writing the grouped frame or black; frames left out by the grid are skipped. Write the aligned sidecar and the summary; print one line per camera (`frames`, `achieved_fps`, `gap_pct`, `WARNING` above 10%).
- [ ] Step 4: tests pass; full `pytest -q` passes.
- [ ] Step 5: commit `feat(tools): align_take turns a raw take into aligned videos`.

### Task 4: Wire into `main.py`, remove the re-encoding recorder

**Files:**
- Modify: `linecaller/live/recorder.py` (becomes a thin `RecordingManager` over receivers: `start_recording(cameras, receiver) -> str`, `stop_recording() -> Optional[str]`), `linecaller/live/main.py:200-246,384-388`, `linecaller/live/stream_pipeline.py:95-99,118-131` (drop recording from `tick`, remove `flush_recording`, `recording_fps`)
- Test: `tests/test_recorder.py` (replace re-encoding tests; keep grid tests that move to `tests/test_sei_sync.py` if they test the synchronizer)

**Interfaces:**
- Consumes: Task 2 `start_recording` / `stop_recording` per receiver; Task 3 CLI.

- [ ] Step 1: tests: `test_start_creates_raw_paths_per_camera` (fake receivers record the paths: `<base>/<date>/<time>/raw/camera_{id}_{pos}.h264`); `test_stop_returns_session_and_stats` (fake receivers return `RawStats`, summary printed per camera); `test_signal_handler_requests_quit_without_exit` (handler sets `AppState.QUIT`, does not raise `SystemExit`).
- [ ] Step 2: run, expect FAIL.
- [ ] Step 3: implement; after `stop_recording` in `main.py`, start `subprocess.Popen([sys.executable, "-m", "linecaller.tools.align_take", path])` and print `aligning <path> in the background`. `_signal_handler` only sets QUIT (the run loop's `finally` stops cleanly). In `--simulate`, `r` prints that recording needs live streams.
- [ ] Step 4: full `pytest -q` passes; `ruff check` clean on touched files.
- [ ] Step 5: commit `feat(live): record raw streams, align after stop; remove re-encoding writer`.
- [ ] Step 6: loopback test `tests/test_record_loopback.py::test_loopback_record_and_align` (skip if `gi`/GStreamer or `h264parse`/`rtph264pay` missing; marked `integration`). PyAV makes ~120 frames (2 s, 60 fps, libx264 baseline, keyframe every 30, gray = frame number); before each AU insert our SEI NAL with `capture_ns = t0 + k*16_666_667`. Push AUs with pts into `appsrc ! h264parse ! rtph264pay pt=106 ! udpsink host=127.0.0.1 port=<free port>` at real time. Run the real `CameraStreamReceiver` on that port, `start_recording` after 0.2 s, stop after the last frame, then `align_take`. Assert:
  - `RawStats.frames` ≥ 100 and `missing_capture_ns == 0`
  - every sidecar `capture_ns` is one of the sent values (exact match, no fallback)
  - the raw file starts at a keyframe and decodes with PyAV
  - aligned mp4 opens with fps 60
  - decoded display frames kept arriving while recording (count > 0 after start)
  Run `pytest tests/test_record_loopback.py -v` → PASS; commit `test(live): loopback record + align`. Run the same test on the Mac in Task 5.

### Task 5: Docs, then the 30 s live check (manual, on the Mac)

- [ ] Step 1: update `docs/roadmap.md` (recording design, cams 2 and 3, the 12-06 take is ~17 s and broken), `docs/line-calling.md` recording section, the two 2026-12-20 audit docs (mark R1–R6, T1, T2 done). Commit `docs: raw stream recording`.
- [ ] Step 2 (with the user): on the Mac, `pip install av`, run `pytest tests/test_record_loopback.py -v` (must PASS before using the Pis); record 30 s with all 6 Pis; pass = every aligned mp4 opens, `achieved_fps` ≥ 57 and `gap_pct` < 10% per camera, `missing_capture_ns` = 0 in `recording_summary.json`.

---

**Execution:** recommend Native — 5 tasks in a chain (each uses the previous one's interface), and the risky part is the live check, which only a real recording settles.
