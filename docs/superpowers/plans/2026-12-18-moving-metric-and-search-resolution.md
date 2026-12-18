# Moving-Ball Metric and Search-Resolution Experiment Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Score the speed benchmark on moving balls only, then measure whether a full-frame search at reduced input size (960 / 800 / 640 px) keeps enough of them to let every untracked camera be searched far more often.

**Architecture:** (1) The benchmark's "detections kept" reference drops static detections with the same rule the rally cleaner uses (`clean_rallies.static_mask`, per camera). (2) A `ScaledDetector` wraps the full-frame `BatchDetector`: it resizes the frame to the requested width, detects, and maps coordinates back to full resolution; crops stay at native resolution. `CropsRoundRobin` gains `full_per_set` so the cheaper search can cover several untracked cameras per set. (3) An experiment on the tuning take decides, with a gate, whether any size is good enough to build on.

**Tech Stack:** Python 3, PyTorch/Ultralytics (ROCm, torch-graph backend, fp16), OpenCV, pandas, pytest.

**Spec:** `docs/speed-benchmark.md` ("Why crops miss the ball", "Next options" 2 and 3) and this conversation's decision on 2026-12-18. The court-only search was measured and dropped (the court area plus the ball-in-air margin covers 79–100% of each frame); do not revive it here.

## Global Constraints

- Python env: `~/.pyenv/versions/tennis-analysis-env/bin/python`.
- Never use take `2026-09-15/09-20-36`.
- Tuning take: `2026-09-15/10-58-29` only. Held-out: `11-05-57`, `11-18-43`, run only for a setting that passes on the tuning take.
- Budget: 60 six-camera sets/s (16.7 ms per set). Backend `torch-graph`, `--fp16`.
- Pass mark (new): **moving-ball detections kept ≥ 98%**, and against `full` at 1280 on the same take: precision and call accuracy each drop ≤ 1 point, real bounces kept drop ≤ 2 points.
- Do not change the reference `analysis/detections.csv` files or the bounce labels.
- Long command output goes to a file under the plan's workspace; read its tail.

## Review Focus

1. A scaled run's coordinates must be full-resolution pixels; a missed scale-back would score ~0% and look like "the model fails at 640" (Task 2 test pins it).
2. Static detections that move slightly (a ball rolling slowly by the fence) stay in the reference; that is intended, `static_mask` is the project's one definition.
3. `full_per_set` larger than the number of untracked cameras must not search a tracked camera or one camera twice (Task 3 test).
4. Reduced-size localisation error vs the 3 px match tolerance: the kept metric for a scaled run uses a tolerance of 3 px × (1280 / size), stated in the report; the call-level bar guards precision.
5. Frame heights not divisible by 32 after resizing (450 → padded 480, 360 → 384) must still go through one GPU graph shape per detector (Task 2 test feeds a 1280×720 frame at 800).

---

### Task 1: Moving-ball "detections kept" metric

**Files:**
- Modify: `linecaller/tools/speed_bench.py` (`detections_kept`, `score_cmd`, score CLI)
- Test: `tests/test_speed_bench.py`

**Interfaces:**
- Produces: `moving_reference(full: pd.DataFrame, fps: float) -> pd.DataFrame`: rows of `full` with `kind == "det"` that `clean_rallies.static_mask` (applied per `camera_id`, with `fps`) marks not static.
- Produces: score CLI flag `--tol-px FLOAT` (default `KEPT_TOL_PX` = 3.0). The score line gains `moving detections kept near bounces k/n (p%)` after the existing `detections kept near bounces`; both use `--tol-px`, which is also printed in the line as `tol N px`.

- [ ] **Step 1: Write the failing tests** in `tests/test_speed_bench.py`:

```python
def test_moving_reference_drops_static_rows():
    # camera 0: a ball sitting at (100, 100) for 40 frames (static) and one moving ball
    # camera 1: the same still spot must be judged on camera 1's rows only
    rows = [[0, f, "det", 100.0, 100.0, 0.9, ""] for f in range(40)]
    rows += [[0, f, "det", 300.0 + 20 * f, 200.0, 0.9, ""] for f in range(40)]
    rows += [[1, 5, "det", 100.0, 100.0, 0.9, ""]]
    full = pd.DataFrame(rows, columns=schema.names(schema.DETECTIONS))
    ref = moving_reference(full, fps=30.0)
    assert set(ref[ref.camera_id == 0].cx) == {300.0 + 20 * f for f in range(40)}
    assert len(ref[ref.camera_id == 1]) == 1


def test_moving_reference_ignores_non_det_rows():
    full = pd.DataFrame([[0, 1, "marker", 0.0, 0.0, 0.0, ""]], columns=schema.names(schema.DETECTIONS))
    assert moving_reference(full, fps=30.0).empty
```

- [ ] **Step 2: Run them to verify they fail**

Run: `~/.pyenv/versions/tennis-analysis-env/bin/python -m pytest tests/test_speed_bench.py -k moving_reference -v`
Expected: FAIL with `ImportError: cannot import name 'moving_reference'`

- [ ] **Step 3: Implement `moving_reference` and wire it into `score_cmd`** (`detections_kept(moving_reference(full, fps), strat, ...)` for the new figure; `--tol-px` passed to both calls).

- [ ] **Step 4: Run the bench tests**

Run: `~/.pyenv/versions/tennis-analysis-env/bin/python -m pytest tests/test_speed_bench.py -v`
Expected: all PASS

- [ ] **Step 5: Re-score every existing run on the tuning take** (`speed_bench.py score <name> --takes 10-58-29` for `full_fp16` and every folder under `recordings/2026-09-15/10-58-29/analysis/bench/`).
Expected: `full_fp16` moving kept ≈ 100%; `crops_rr c384 r1` ≈ 83% and `c256 r2` ≈ 71% (the hand-computed figures in `docs/speed-benchmark.md`, within ±2 points). A larger gap is a finding about either the hand figure or the new code: find which before going on.

- [ ] **Step 6: Update `docs/speed-benchmark.md`**: fill the "Moving-ball det. kept" column for every row (add the missing `crops_rr c320 r1` row and full's p95 47.6 ms while there), replace the pass mark with the one in Global Constraints, and change "Next options" 3 to done.

- [ ] **Step 7: Commit**

```bash
git add linecaller/tools/speed_bench.py tests/test_speed_bench.py docs/speed-benchmark.md eval/bench/
git commit -m "feat(speed): score moving-ball detections kept; pass mark on moving balls"
```

### Task 2: Reduced-size full-frame search

**Files:**
- Create: `linecaller/speed/scaled.py`
- Modify: `linecaller/tools/speed_bench.py` (`run_strategy`, `build_strategy`, `params`, `score_cmd`, run CLI)
- Test: `tests/test_speed_scaled.py`, `tests/test_speed_bench.py`

**Interfaces:**
- Produces: `ScaledDetector(det, width: int)` with `.detect(images: list[np.ndarray]) -> list[Dets]`: each image is resized with `cv2.INTER_AREA` to `width` × `round(h * width / w)`, passed to `det.detect`, and every `(x, y, conf)` is returned as `(x * w / width, y * h / height, conf)`. `width >= w` passes images through untouched. `.warmup(image_shape)` warms `det` with the resized shape.
- Produces: `run_strategy(take_dir, strategy, seconds=None, fps=None, cams=None)`: `cams` (a list of camera ids) keeps only those cameras' videos; `None` keeps all. Run CLI flag `--cams INT...` (default all), recorded as `params.cams` only when given. `score` restricts the moving-ball reference to `params.cams` when present and reports calls as `n/a (camera subset)`, because the labels cover bounces the subset can't see.
- Produces: run CLI flag `--full-size INT` (default 1280). `build_strategy` builds `det_full` with `imgsz=a.full_size` and wraps it in `ScaledDetector` when `a.full_size < 1280`; `params(a)` records `full_size` for every strategy.

- [ ] **Step 1: Write the failing tests** in `tests/test_speed_scaled.py`, reusing a white-square fake detector like `tests/test_speed_strategies.py::FakeDetector`:

```python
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
```

And in `tests/test_speed_bench.py` (write three tiny `camera_<id>_*.mp4` files with `cv2.VideoWriter`, 5 frames each, and a strategy stub that records the camera ids of each step):

```python
def test_run_strategy_cams_keeps_only_those_cameras(tmp_path):
    ...  # cameras 0, 1, 5 on disk
    rows, timing = run_strategy(tmp_path, stub, fps=30, cams=[0, 1])
    assert stub.seen == [{0, 1}] * 5 and timing["sets"] == 5
```

- [ ] **Step 2: Run to verify they fail**

Run: `~/.pyenv/versions/tennis-analysis-env/bin/python -m pytest tests/test_speed_scaled.py tests/test_speed_bench.py -k "scaled or full_size or cams" -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'linecaller.speed.scaled'` and `TypeError: ... unexpected keyword argument 'cams'`

- [ ] **Step 3: Implement `ScaledDetector`, `--full-size`, `--cams`, the `params` entries, and the subset scoring.**

- [ ] **Step 4: Run the tests, plus a GPU smoke run**

Run: `~/.pyenv/versions/tennis-analysis-env/bin/python -m pytest tests/test_speed_scaled.py tests/test_speed_bench.py -v`
Expected: all PASS
Run: `speed_bench.py run 2026-09-15/10-58-29 --strategy full --fp16 --full-size 800 --seconds 5 --name smoke_800`
Expected: completes; `timing.json` has `params.full_size == 800`; `detections.csv` has `cx` values above 800 (full-resolution coordinates). Delete the `smoke_800` folder afterwards.

- [ ] **Step 5: Commit**

```bash
git add linecaller/speed/scaled.py linecaller/tools/speed_bench.py tests/test_speed_scaled.py tests/test_speed_bench.py
git commit -m "feat(speed): --full-size reduced-size search and --cams camera subset"
```

### Task 3: Several untracked cameras searched per set

**Files:**
- Modify: `linecaller/speed/strategies.py` (`CropsRoundRobin`)
- Modify: `linecaller/tools/speed_bench.py` (run CLI, `build_strategy`, `params`)
- Test: `tests/test_speed_strategies.py`

**Interfaces:**
- Consumes: `ScaledDetector` (Task 2), only through `det_full`.
- Produces: `CropsRoundRobin(..., full_per_set: int = 1)`: on a reacquire set, up to `full_per_set` cameras without a live track get a full-frame search, taken in round-robin order, each at most once, all in one `det_full.detect` call. `CropsMotion` keeps `full_per_set = 1`. Run CLI flag `--full-per-set INT` (default 1), recorded in `params` for `crops_rr`.

- [ ] **Step 1: Write the failing tests**:

```python
def test_full_per_set_searches_several_untracked_cameras_in_one_call():
    full, crop = FakeDetector(), FakeDetector()
    s = CropsRoundRobin(full, crop, crop=384, reacquire_every=1, full_per_set=3)
    s.step(0, {c: frame() for c in range(6)})
    assert full.calls == [[(H, W)] * 3]


def test_full_per_set_never_repeats_or_searches_a_tracked_camera():
    full, crop = FakeDetector(), FakeDetector()
    s = CropsRoundRobin(full, crop, crop=384, reacquire_every=1, full_per_set=6)
    s.step(0, {0: frame([(100, 100)]), 1: frame()})  # camera 0 picks up a track here
    full.calls.clear()
    s.step(1, {0: frame([(102, 100)]), 1: frame()})
    assert full.calls == [[(H, W)]]  # only camera 1


def test_full_per_set_rotates_over_untracked_cameras():
    full, crop = FakeDetector(), FakeDetector()
    s = CropsRoundRobin(full, crop, crop=384, reacquire_every=1, full_per_set=2)
    searched = []
    for f in range(3):
        s.step(f, {c: frame() for c in range(6)})
        searched.append(set(s.last_full_cams))
    assert searched == [{0, 1}, {2, 3}, {4, 5}] and s.stats()["full_images"] == 6
```

`last_full_cams: list[int]` is a new `CropsRoundRobin` attribute: the cameras given a full-frame search in the latest step.

- [ ] **Step 2: Run to verify they fail**

Run: `~/.pyenv/versions/tennis-analysis-env/bin/python -m pytest tests/test_speed_strategies.py -k full_per_set -v`
Expected: FAIL with `TypeError: ... unexpected keyword argument 'full_per_set'`

- [ ] **Step 3: Implement**: replace `_full_cam` with `_full_cams(f, cams) -> list[int]` (the `CropsMotion` override returns at most one camera), batch the full frames in one call, and add the CLI flag.

- [ ] **Step 4: Run all speed tests**

Run: `~/.pyenv/versions/tennis-analysis-env/bin/python -m pytest tests/test_speed_strategies.py tests/test_speed_bench.py tests/test_speed_scaled.py -v`
Expected: all PASS (the existing round-robin tests unchanged)

- [ ] **Step 5: Commit**

```bash
git add linecaller/speed/strategies.py linecaller/tools/speed_bench.py tests/test_speed_strategies.py
git commit -m "feat(speed): --full-per-set searches several untracked cameras per set"
```

### Task 4: The experiment and the write-up

**Files:**
- Modify: `docs/speed-benchmark.md`, `docs/roadmap.md`
- Create: `eval/bench/*.md` (score output)

- [ ] **Step 1: Accuracy per size.** On 10-58-29: `run --strategy full --fp16 --full-size S --name full_S` for S in 960, 800, 640, then `score full_S --takes 10-58-29 --tol-px T` with T = 3 × 1280 / S (4.0, 4.8, 6.0).
Gate A: the smallest S whose moving kept ≥ 98% and whose calls meet the call bar against `full_fp16`. If no S passes, skip to Step 4 and record "reduced-size search loses far balls".

- [ ] **Step 2: Acquisition with that size.** On 10-58-29: `run --strategy crops_rr --fp16 --crop 384 --reacquire-every 1 --full-size S --full-per-set K --name rr_c384_sS_kK` for K in 1, 2, 3; score each with `--tol-px 3` (crops are at native resolution; full-frame detections from the search are the minority).
Gate B: the fastest setting with ≥ 60 sets/s that meets the pass mark. If none, try crop 256 with the best K once, then stop.

- [ ] **Step 2b: One side only (cameras 0, 1, 2 on one GPU).** On 10-58-29, with `--cams 0 1 2`: `full` at 1280; `full` at Gate A's S (if any); `crops_rr c384 r1` at 1280 and at Gate A's S, K = 1. Name them `side_<setting>`; score each.
Records sets/s and moving kept on cameras 0–2 for the write-up's one-side table. It is not a gate: the decision stays on six cameras unless a one-side setting passes and no six-camera one does, in which case the write-up says so.

- [ ] **Step 3: Held-out check** (only if Gate B passed): run the winning setting and `full` (1280, fp16) on 11-05-57 and 11-18-43, score both takes.
Expected for "done": the pass mark holds on both held-out takes.

- [ ] **Step 4: Write up**: add a "Reduced-size search" section to `docs/speed-benchmark.md` (size table: sets/s, moving kept, calls; acquisition table; one-side table; the decision). Update the roadmap's Phase 6 bullet: either the setting Phase 6 builds, or "remaining routes: 60 fps re-check, epipolar seeding after Phase 1 calibration".

- [ ] **Step 5: Commit**

```bash
git add docs/speed-benchmark.md docs/roadmap.md eval/bench/
git commit -m "docs: reduced-size search experiment and decision"
```
