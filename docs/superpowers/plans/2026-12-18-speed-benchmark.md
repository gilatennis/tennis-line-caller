# Speed Benchmark Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Measure whether the detector side of the pipeline can keep up with 6 cameras at 60 fps on this box (RX 6700 XT) without losing line-call accuracy, and decide which detection strategy Phase 6 builds.

**Architecture:** Three measurements, cheapest first. (1) Micro: raw detector throughput per backend / precision / batch / input size, plus CPU video decode cost. (2) Strategy runs: drive the detector over a recorded take with a strategy (full frames, ball-centred crops + periodic full-frame reacquisition, crops + CPU motion pre-filter), timing every six-camera frame set and writing a `detections.csv` per strategy. (3) Accuracy: replay those detections through the existing causal engine (`ReplaySession`) and score with `run_eval.py`, so a strategy is judged on line calls, not on boxes.

**Tech Stack:** Python 3 (`~/.pyenv/versions/tennis-analysis-env/bin/python`), PyTorch 2.7 + ROCm 6.3, ultralytics 8.3.126 (YOLO26s v2, `models/ball_detection/weights/best.pt`), onnxruntime-rocm 1.22 (providers MIGraphX, ROCM, CPU), OpenCV 4.11, PyAV 16, pytest.

**Spec:** `docs/roadmap.md` — "Next: end to end on the 30 fps data" step 3, and "Phase 6 — Real-time". Background only (written for 90 fps): `docs/async-detector-refactor.md`, `docs/cpu-pre-filter-plan.md`.

## Global Constraints

- Budget: **16.7 ms per six-camera frame set** (60 fps). A strategy "fits" when its sustained throughput is ≥ 60 sets/s **with decode running concurrently**; per-set latency may exceed 16.7 ms if work is pipelined, but p95 end-to-end detector latency must stay ≤ 100 ms (the call delay is ~1.1 s, dominated by the parked-ball window, not by the detector).
- Detector input scale stays 1:1 with the camera image: full frames at `imgsz=1280`; crops are fed at `imgsz` = crop size (no resizing), because the model was trained on full 1280 frames with small balls.
- Data: 2026-09-15 takes only (30 fps). Tune strategy parameters (crop size, reacquire period, motion thresholds) on **10-58-29 only**; report **11-05-57 and 11-18-43 as held-out**. Never touch take 09-20-36.
- Baseline accuracy to preserve (full-frame, replay, held-out takes): precision 95%, call accuracy 99%, real bounces kept as in `eval/report.md`. A strategy is "acceptable" if precision and call accuracy each drop ≤ 1 point and real bounces kept drop ≤ 2 points vs full-frame on the held-out takes.
- 30 fps caveat: ball moves twice as far per frame as at 60 fps, so crop tracking here is a pessimistic test. Say so in the report.
- Do not modify `analysis/detections.csv`, `calls.csv` or `eval/bounces.json` of any take. Strategy outputs go to `recordings/2026-09-15/<take>/analysis/bench/<strategy>/`.
- Python: 4-space indent, ruff line length 120. Tests run with `~/.pyenv/versions/tennis-analysis-env/bin/python -m pytest`.

## Review Focus

1. **A crop near the image border** (ball near the frame edge): the crop must be shifted inside the image, not shrunk or padded, and detections mapped back must stay inside the frame. Test in Task 2.
2. **The same ball seen in two overlapping crops** (two tracks close together): mapped detections must be de-duplicated, or the call engine sees two balls. Test in Task 2.
3. **A camera with no frame this tick** (video ended early / mixed lengths): the strategy runner must emit no detections for that camera and keep going, as `detect_frames` does. Test in Task 4.
4. **Timing that excludes GPU work** (asynchronous ROCm kernels): every timed region must end with `torch.cuda.synchronize()`, or numbers look 5× too good. Test in Task 1 asserts the timer calls synchronize.
5. **Replay from an alternate detections file reading the default one by mistake**: Task 5 test writes a different file and checks its rows are the ones replayed.

---

## File Structure

- Create `linecaller/speed/__init__.py` — package for benchmark-only code (nothing in the live path imports it until Phase 6 picks a winner).
- Create `linecaller/speed/timing.py` — `Timer` (GPU-synchronised wall clock) and `summarize(ms_list) -> dict`.
- Create `linecaller/speed/crops.py` — pure geometry: crop boxes, mapping crop detections back to frame coordinates, de-duplication.
- Create `linecaller/speed/batch_detector.py` — `BatchDetector`: one detector call on a list of same-size images, backends `torch` / `onnx`, fp32 / fp16.
- Create `linecaller/speed/motion.py` — CPU motion pre-filter: per-camera candidate points from frame differencing.
- Create `linecaller/speed/strategies.py` — `FullFrame`, `CropsRoundRobin`, `CropsMotion`: each decides, per frame set, which images to send to the detector, and returns `{cam: [(cx, cy, conf)]}`.
- Create `linecaller/tools/speed_bench.py` — CLI with subcommands `micro`, `run`, `score`.
- Modify `linecaller/calls/replay_session.py` — `cache_frames(take_dir, detections_path=None)`; `ReplaySession(..., detections_path=None)`.
- Modify `linecaller/tools/replay_take.py` — `run(..., detections_path=None, out_dir=None)`.
- Tests: `tests/test_speed_timing.py`, `tests/test_speed_crops.py`, `tests/test_speed_batch_detector.py`, `tests/test_speed_motion.py`, `tests/test_speed_strategies.py`, `tests/test_replay_session.py` (extend), `tests/test_speed_bench.py`.
- Create `docs/speed-benchmark.md` — results and decision; update `docs/roadmap.md`.

---

### Task 1: Timing helpers and the micro benchmark

**Files:**
- Create: `linecaller/speed/__init__.py`, `linecaller/speed/timing.py`, `linecaller/speed/batch_detector.py`, `linecaller/tools/speed_bench.py`
- Test: `tests/test_speed_timing.py`, `tests/test_speed_batch_detector.py`

**Interfaces:**
- Produces:
  - `Timer(sync: bool = True)` context manager; `.ms: float` after exit. When `sync` and `torch.cuda.is_available()`, calls `torch.cuda.synchronize()` on enter and exit.
  - `summarize(ms: list[float]) -> dict` with keys `n, mean, p50, p95, max` (floats rounded to 0.01; `n` int). Empty list → `{"n": 0}`.
  - `BatchDetector(model_path: str, imgsz: int, backend: str = "torch", half: bool = False, conf: float = 0.45, iou: float = 0.45, batch: int = 1)`; `.detect(images: list[np.ndarray]) -> list[list[tuple[float, float, float]]]` — one list of `(cx, cy, conf)` per image, in that image's pixel coordinates. `backend="onnx"` exports once to `models/ball_detection/weights/best_<imgsz>_b<batch>_<fp16|fp32>.onnx` (ultralytics `export(format="onnx", imgsz=..., half=..., batch=..., dynamic=False)`) if missing, then loads it through ultralytics `YOLO(onnx_path)`, which picks the onnxruntime providers.
  - `speed_bench.py micro [--sizes 1280 384 256] [--batches 1 6 12] [--backends torch onnx] [--runs 100]` prints a table: backend, precision, imgsz, batch, ms per call (p50/p95), ms per image, images/s; plus a decode row: ms per frame for `cv2.VideoCapture` and PyAV on one 1280×720 take video, single-threaded, and 6 videos decoded in 6 threads (frames/s total).

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_speed_timing.py
def test_summarize_percentiles():
    s = summarize([1.0, 2.0, 3.0, 4.0, 100.0])
    assert s["n"] == 5 and s["p50"] == 3.0 and s["max"] == 100.0
    assert s["p95"] > 4.0

def test_summarize_empty():
    assert summarize([]) == {"n": 0}

def test_timer_synchronizes(monkeypatch):
    calls = []
    monkeypatch.setattr(torch.cuda, "is_available", lambda: True)
    monkeypatch.setattr(torch.cuda, "synchronize", lambda: calls.append(1))
    with Timer() as t:
        pass
    assert len(calls) == 2 and t.ms >= 0.0

# tests/test_speed_batch_detector.py  (skip if best.pt missing)
def test_batch_matches_single_on_same_images():
    # 3 copies of a real frame from 11-05-57 camera 2, frame 1000
    single = BatchDetector(MODEL, imgsz=1280).detect([img])[0]
    batched = BatchDetector(MODEL, imgsz=1280, batch=3).detect([img, img, img])
    assert len(batched) == 3
    for dets in batched:
        assert len(dets) == len(single)
        for (x, y, c), (x0, y0, c0) in zip(sorted(dets), sorted(single)):
            assert abs(x - x0) < 1.0 and abs(y - y0) < 1.0 and abs(c - c0) < 0.02

def test_half_close_to_full_precision():
    # same frame; fp16 detections within 1.5 px and 0.05 conf of fp32
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `~/.pyenv/versions/tennis-analysis-env/bin/python -m pytest tests/test_speed_timing.py tests/test_speed_batch_detector.py -v`
Expected: FAIL with `ModuleNotFoundError: linecaller.speed`

- [ ] **Step 3: Implement `timing.py`, `batch_detector.py` and the `micro` subcommand**

`BatchDetector.detect` calls the ultralytics model once with the list (`model(images, imgsz=, conf=, iou=, half=, device=, verbose=False)`); pad the list to `batch` with the last image for ONNX (fixed batch), and drop the padded results. Frames are mono stored as 3-channel BGR in the videos; pass them as decoded.

- [ ] **Step 4: Run the tests to verify they pass**

Run: same command. Expected: PASS.

- [ ] **Step 5: Run the micro benchmark and save its output**

Run: `~/.pyenv/versions/tennis-analysis-env/bin/python -m linecaller.tools.speed_bench micro --out docs/speed-benchmark-micro.txt`
Expected: a table with every backend × precision × size × batch cell (or a printed `skipped: <reason>` for a cell that fails to export/run, e.g. MIGraphX compile errors — record, don't fix, in this task).

- [ ] **Step 6: Commit**

```bash
git add linecaller/speed tests/test_speed_timing.py tests/test_speed_batch_detector.py linecaller/tools/speed_bench.py docs/speed-benchmark-micro.txt
git commit -m "feat(speed): timing helpers, batched detector, micro benchmark"
```

---

### Task 2: Crop geometry

**Files:**
- Create: `linecaller/speed/crops.py`
- Test: `tests/test_speed_crops.py`

**Interfaces:**
- Produces:
  - `crop_box(cx: float, cy: float, size: int, width: int, height: int) -> tuple[int, int]` — top-left `(x0, y0)` of a `size`×`size` crop centred on `(cx, cy)`, shifted (not shrunk) to lie fully inside the image.
  - `to_frame(dets: list[tuple[float, float, float]], x0: int, y0: int) -> list[tuple[float, float, float]]`.
  - `dedupe(dets: list[tuple[float, float, float]], radius_px: float = 4.0) -> list[tuple[float, float, float]]` — keep the highest-confidence detection within `radius_px` of each other.

- [ ] **Step 1: Write the failing tests**

```python
def test_crop_centred(): assert crop_box(640, 360, 320, 1280, 720) == (480, 200)
def test_crop_shifted_at_left_top_edge(): assert crop_box(10, 5, 320, 1280, 720) == (0, 0)
def test_crop_shifted_at_right_bottom_edge(): assert crop_box(1275, 715, 320, 1280, 720) == (960, 400)
def test_to_frame_offsets(): assert to_frame([(10.0, 20.0, 0.9)], 480, 200) == [(490.0, 220.0, 0.9)]
def test_dedupe_keeps_best_of_overlap():
    assert dedupe([(100, 100, 0.5), (102, 101, 0.8), (300, 300, 0.6)]) == [(102, 101, 0.8), (300, 300, 0.6)]
```

- [ ] **Step 2: Run them to verify they fail** — `pytest tests/test_speed_crops.py -v`, expected ImportError.
- [ ] **Step 3: Implement `crops.py`** (pure Python, no numpy needed).
- [ ] **Step 4: Run them to verify they pass.**
- [ ] **Step 5: Commit** — `git commit -m "feat(speed): crop geometry"`

---

### Task 3: CPU motion pre-filter

**Files:**
- Create: `linecaller/speed/motion.py`
- Test: `tests/test_speed_motion.py`

**Interfaces:**
- Produces: `MotionPrefilter(downscale: int = 2, diff_thresh: int = 25, min_area: int = 2, max_area: int = 150, max_candidates: int = 4)`; `.push(cam: int, gray: np.ndarray) -> list[tuple[float, float]]` — candidate centres in full-resolution pixels from `|frame_t − frame_{t−1}|` on a `downscale`d grayscale image, thresholded, connected components with area in `[min_area, max_area]` (downscaled px), largest-first, at most `max_candidates`. First frame for a camera returns `[]`.

- [ ] **Step 1: Write the failing tests**

```python
def test_first_frame_has_no_candidates(): ...  # push once -> []
def test_moving_square_is_found():
    # 720x1280 black, then a 6x6 white square at (400, 300): candidate within 4 px of (403, 303)
def test_static_scene_gives_nothing():  # same frame twice -> []
def test_large_change_is_ignored():     # 200x200 block appears (a player) -> no candidate for it
def test_candidates_capped():           # 10 small squares -> 4 candidates
```

- [ ] **Step 2: Run them to verify they fail.**
- [ ] **Step 3: Implement with `cv2.absdiff`, `cv2.threshold`, `cv2.connectedComponentsWithStats`.** Inputs from the videos are BGR; convert once with `cv2.cvtColor(..., COLOR_BGR2GRAY)` in the caller (Task 4), and time that conversion as part of the pre-filter.
- [ ] **Step 4: Run them to verify they pass.**
- [ ] **Step 5: Commit** — `git commit -m "feat(speed): CPU motion pre-filter"`

---

### Task 4: Strategies and the `run` subcommand

**Files:**
- Create: `linecaller/speed/strategies.py`
- Modify: `linecaller/tools/speed_bench.py` (add `run`)
- Test: `tests/test_speed_strategies.py`

**Interfaces:**
- Consumes: `BatchDetector` (Task 1), `crop_box`/`to_frame`/`dedupe` (Task 2), `MotionPrefilter` (Task 3), `BallTracker.update(cam_id, raw: list[Detection], dt=1.0) -> list[Detection]` (existing; returned items carry `bbox_xyxy` and `status`).
- Produces:
  - Protocol: `strategy.step(frame_idx: int, frames: dict[int, np.ndarray | None]) -> dict[int, list[tuple[float, float, float]]]`; `strategy.stats() -> dict` (counts: full-frame images, crop images, detector calls).
  - `FullFrame(det_full: BatchDetector)` — all available cameras, one batched call.
  - `CropsRoundRobin(det_full: BatchDetector, det_crop: BatchDetector, crop: int = 384, reacquire_every: int = 1, max_tracks_per_cam: int = 2)` — per camera: one crop per live track (tentative or confirmed, nearest first, at most `max_tracks_per_cam`) centred on the tracker's predicted position; cameras with no live track wait for reacquisition. Reacquisition: every `reacquire_every` sets, the next camera in round-robin order (skipping ones with a confirmed track) gets a full frame. All crops of a set go in one batched `det_crop` call; the full frame in one `det_full` call. Feed the frame-coordinate detections back to the per-camera `BallTracker`.
  - `CropsMotion(det_full, det_crop, prefilter: MotionPrefilter, crop: int = 384, max_tracks_per_cam: int = 2, full_every: int = 30)` — like `CropsRoundRobin`, but cameras without a live track get crops at the pre-filter's candidates (≤ `max_candidates`); a full frame per camera every `full_every` sets as a safety net (round-robin).
  - `speed_bench.py run <date>/<time> --strategy full|crops_rr|crops_motion [--crop 384] [--reacquire-every 1] [--fp16] [--backend torch|onnx] [--seconds N]` — reads all camera videos in lockstep (same as `replay_session.detect_frames`), decode in a thread per camera feeding a queue (so decode overlaps detection, as live), times each set's `step` with `Timer`, writes `analysis/bench/<strategy>[_<suffix>]/detections.csv` (columns from `schema.DETECTIONS`, `kind="det"`, empty `track_id`) and `timing.json` = `{"strategy", "params", "sets", "step_ms": summarize(...), "decode_ms_per_set": summarize(...), "sets_per_s", "fits_60": bool, **strategy.stats()}`. `fits_60` = `sets_per_s >= 60`.

- [ ] **Step 1: Write the failing tests** (fake detector: a stub with `.detect(images)` returning a ball at a fixed frame position mapped into whatever crop contains it; no GPU)

```python
def test_full_frame_calls_detector_once_per_set(): ...      # 6 cams -> 1 call with 6 images
def test_crops_follow_the_ball_after_reacquisition():
    # ball moves 20 px/frame; after the round-robin full frame finds it in cam 2,
    # subsequent sets send cam 2 a 384 crop containing the ball and return it in frame coords
def test_lost_ball_returns_to_reacquisition(): ...          # ball leaves -> track dies -> full frames resume for that cam
def test_camera_without_frame_is_skipped(): ...             # frames[3] = None -> no key 3 detections, no crash
def test_overlapping_crops_are_deduped(): ...               # two tracks 10 px apart -> one detection
def test_motion_candidates_become_crops(): ...              # prefilter stub returns (500, 300) -> a crop containing it is sent
```

- [ ] **Step 2: Run them to verify they fail.**
- [ ] **Step 3: Implement `strategies.py` and the `run` subcommand.**
- [ ] **Step 4: Run them to verify they pass.**
- [ ] **Step 5: Smoke run** — `python -m linecaller.tools.speed_bench run 2026-09-15/10-58-29 --strategy full --seconds 20`. Expected: `analysis/bench/full/detections.csv` and `timing.json`; full-frame `step_ms.p50` within 25% of the micro benchmark's batch-6 1280 number.
- [ ] **Step 6: Commit** — `git commit -m "feat(speed): detection strategies and timed strategy runs"`

---

### Task 5: Replay and score a strategy's detections

**Files:**
- Modify: `linecaller/calls/replay_session.py`, `linecaller/tools/replay_take.py`, `linecaller/tools/speed_bench.py` (add `score`)
- Test: `tests/test_replay_session.py` (extend), `tests/test_speed_bench.py`

**Interfaces:**
- Produces:
  - `cache_frames(take_dir, detections_path=None)` — reads `detections_path` if given, else `analysis/detections.csv` (unchanged default).
  - `ReplaySession(..., detections_path=None)` passes it through; the "not found" check uses the effective path.
  - `replay_take.run(..., detections_path=None, out_dir=None)` — writes `calls.csv`/`summary.json` to `out_dir` (default `analysis/replay`, unchanged).
  - `speed_bench.py score <strategy_dir_name> [--takes ...]` — for each take: replay `analysis/bench/<name>/detections.csv` into `analysis/bench/<name>/`, then `run_eval.main(["--calls", "analysis/bench/<name>/calls.csv", "--takes", ...])`; plus a **detections-kept** table: for every labelled bounce (`eval/bounces.json`, frame `f`), the share of full-frame `analysis/detections.csv` detections in frames `f ± scale_window(5, fps)` that have a strategy detection on the same camera and frame within 3 px. Writes `analysis/bench/<name>/score.md` per run and prints a one-line summary per take.

- [ ] **Step 1: Write the failing tests**

```python
def test_cache_frames_reads_given_path(tmp_path):
    # default analysis/detections.csv has a ball at (1,1); alt file has (500, 400)
    # cache_frames(take, detections_path=alt) yields (500.0, 400.0, conf) and never (1, 1)
def test_replay_run_writes_to_out_dir(tmp_path): ...  # calls.csv lands in out_dir, analysis/replay untouched
def test_detections_kept_counts_matches(): ...       # 4 full-frame dets near a bounce, 3 matched within 3 px -> 0.75
```

- [ ] **Step 2: Run them to verify they fail.**
- [ ] **Step 3: Implement.** Keep defaults byte-identical: `pytest tests/test_replay_session.py tests/test_replay_take.py` must stay green.
- [ ] **Step 4: Run all tests** — `python -m pytest tests -q`; expected all pass (320+ as before, plus the new ones).
- [ ] **Step 5: Sanity check the scorer** — run `speed_bench run --strategy full` on all three takes, then `score full`. Expected: identical precision / accuracy / real-kept to `eval/report.md`'s replay numbers (full-frame through the same engine), detections kept = 100%.
- [ ] **Step 6: Commit** — `git commit -m "feat(speed): replay and score strategy detections"`

---

### Task 6: Run the benchmark, write the decision

**Files:**
- Create: `docs/speed-benchmark.md`
- Modify: `docs/roadmap.md` ("Next" step 3 → done with a one-line result; "Phase 6" gets the chosen strategy and numbers; "Where We Are" replay row)

- [ ] **Step 1: Tune on 10-58-29 only.** For `crops_rr`: `--crop 256|320|384|512`, `--reacquire-every 1|2`. For `crops_motion`: crop 320|384, `full_every` 15|30|60. Pick per strategy the fastest setting whose detections kept ≥ 98% and calls equal full-frame's on 10-58-29. Use the best backend/precision from Task 1.
- [ ] **Step 2: Held-out run.** The picked settings (and `full` with the best backend) on 11-05-57 and 11-18-43; `score` each.
- [ ] **Step 3: Write `docs/speed-benchmark.md`:** micro table; strategy table (sets/s, step p50/p95, decode, fits_60, detections kept, precision, accuracy, real kept per held-out take); GPU/CPU used; the 30 fps caveat; the decision (which strategy Phase 6 builds, or "none fits: next options are …"); a "re-check at 60 fps" note for the first 60 fps session.
- [ ] **Step 4: Update `docs/roadmap.md`, run `scripts/check_docs.sh`** — expected: passes.
- [ ] **Step 5: Commit** — `git commit -m "docs: speed benchmark results and Phase 6 decision"`
