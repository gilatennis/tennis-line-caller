# Frame-Rate-Independent Settings Implementation Plan

> Historical (executed, frozen 2026-12-08; verified by commit `89f0205`, checkboxes were not ticked during execution). Current: roadmap "Frame rate".

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every frame-based setting in the offline pipeline adapts to the take's real frame rate, so a 60 fps take is processed with the same time and speed thresholds that were tuned at 30 fps — while 30 fps output stays byte-identical.

**Architecture:** Settings keep their current values, which stay documented as "tuned at 30 fps". A new `processing/timebase.py` converts them for any frame rate, using one ratio `r = TUNED_FPS / fps`: frame counts × 1/r, frame windows × 1/r, px/frame speeds × r, px/frame² accelerations × r². Each stage takes an `fps` argument, defaulting to 30.0, and the fps is read once per take from the videos. All internal times stay in frames: `t`, `frame` and `rallies.start` don't change meaning.

**Tech Stack:** Python 3.11 (`~/.pyenv/versions/tennis-analysis-env/bin/python`), numpy, pandas, OpenCV, unittest.

**Spec:** No separate spec document; the decision was made in conversation on 2026-12-08. The requirements are the Goal above plus the Global Constraints below.

## Global Constraints

- At fps = 30, every output must be byte-identical to before: `moving.csv`, `rallies.csv`, `static_spots.csv` and `calls.csv` for 10-58-29, 11-05-57 and 11-18-43, and `eval/report.md`. This is the acceptance test for the whole plan.
- Compute the ratio as `TUNED_FPS / fps`, never `x * 30 / fps`, so that at 30 fps it is exactly 1.0 and floats stay identical.
- `TUNED_FPS = 30` lives only in `processing/timebase.py`. `process_take.py` imports it from there.
- Pixel distances (`MEAS_SIGMA`, `STILL_PX`, `JOIN_RADIUS`, `CROP`), chi² gates, vote counts, metres and fractions don't change with fps.
- No retuning. Values are converted, never changed.
- Run tests from `processing/`: `~/.pyenv/versions/tennis-analysis-env/bin/python -m unittest <module>`. The full suite (currently 210 tests) must pass after every task.
- Every script under `processing/tools/` that imports `timebase` must put `processing/` on `sys.path` the way `call_lines.py:24` does: `sys.path.insert(0, str(ROOT / "processing"))`. `process_take.py` and `clean_rallies.py` don't have this line yet. Unit tests run from `processing/` would hide a missing line, so Tasks 1 and 3 each add a test that runs the script as a subprocess from the repo root.
- `scale_count` uses Python's `round`, which rounds .5 to even: `scale_count(3, 25) == 2`. That's acceptable; say so in the docstring.
- Kalman note: `INIT_VEL_SIGMA × r` is exact. `ACC_SIGMA × r²` keeps the same physical acceleration per step. That suits gravity, the main acceleration the model doesn't include, which scales by exactly r². It isn't fully rate-invariant (a continuous white-noise model would scale by r^1.5, and `MEAS_SIGMA` applies per sample), so 60 fps tracking won't be identical in seconds. We accept that: no retuning in this plan, and the labelled 60 fps take measures the effect.
- Commit after each task on `feat/eval-harness`. Do not push or merge.

## Review Focus

1. **Odd frame rates (25, 59.94):** counts round to the nearest frame and are never below 1. `scale_count(5, 59.94) == 10`, `scale_count(1, 25) == 1` (Task 1).
2. **Bad frame-rate metadata (0, NaN, negative):** `take_fps` falls back to 30.0 with a warning to stderr, and the `scale_*` functions raise `ValueError` for fps ≤ 0 or NaN (Task 1).
3. **Cameras recorded at different frame rates in one take:** `take_fps` raises `ValueError` naming each camera's fps, rather than silently using camera 0's (Task 1).
4. **Take folder with no videos (unit-test fixtures, copied analysis folders):** `take_fps` returns 30.0 with a stderr warning and doesn't crash. `call_lines.run` still works on fixtures (Tasks 1 and 5).
5. **Scoring a 60 fps take:** the label-matching tolerance is 2 frames at 30 fps, so it becomes 4 frames at 60 fps; a label 3.5 frames from its event still matches (Task 6).

---

### Task 1: `timebase.py` and the frame-rate reader

**Files:**
- Create: `processing/timebase.py`
- Create: `processing/test_timebase.py`
- Modify: `processing/tools/process_take.py`: delete `TUNED_FPS` and `video_fps`, import both from `timebase`, and reword the warning.
- Modify: `processing/test_process_take.py`, only if it references `video_fps`.

**Interfaces:**
- Produces, all in `timebase`:
  - `TUNED_FPS = 30`
  - `ratio(fps: float) -> float`: returns `TUNED_FPS / fps`; raises `ValueError` if fps is not a finite number above 0.
  - `scale_count(n: int, fps: float) -> int`: returns `max(1, round(n / ratio(fps)))`.
  - `scale_window(w: float, fps: float) -> float`: returns `w / ratio(fps)`.
  - `scale_rate(v: float, fps: float) -> float`: returns `v * ratio(fps)`.
  - `scale_accel(a: float, fps: float) -> float`: returns `a * ratio(fps) ** 2`.
  - `take_fps(take_dir) -> float`: reads every `camera_*.mp4` and returns the rounded common fps. Returns 30.0 with a stderr warning if there are no videos or the metadata is ≤ 0 or NaN. Raises `ValueError` if the cameras differ by more than 0.5 fps.

- [ ] **Step 1: Regenerate, then snapshot, the 30 fps baseline using today's code** (needed by Task 7). Regenerate first so the baseline reflects the current code, not older files on disk.

```bash
cd /home/kevin/projects/tennis-line-caller; PY=~/.pyenv/versions/tennis-analysis-env/bin/python
for t in 10-58-29 11-05-57 11-18-43; do
  $PY processing/tools/process_take.py 2026-09-15/$t --from clean --no-render
  a=recordings/2026-09-15/$t/analysis; mkdir -p $a/pre-fps
  cp $a/moving.csv $a/rallies.csv $a/static_spots.csv $a/calls.csv $a/pre-fps/
done
$PY eval/run_eval.py --takes 10-58-29 11-05-57 11-18-43 --out eval/report.md.pre-fps
```
Expected: 4 files in each `pre-fps/` folder. Comparing reports with `--takes` keeps unlabelled takes out of the comparison.

- [ ] **Step 1b: Process the two 60 fps clips with today's code** (the "before" for Task 7 Step 3). They have no `analysis/` folder yet, so run the full pipeline, detection included:

```bash
for t in 07-06-25 07-57-27; do
  $PY processing/tools/process_take.py 2026-09-15/$t --no-render
  a=recordings/2026-09-15/$t/analysis; mkdir -p $a/pre-fps; cp $a/rallies.csv $a/calls.csv $a/pre-fps/
done
```
Expected: two `calls.csv` files. From now on `run_eval.py` without `--takes` also lists these unlabelled clips, which is harmless.

- [ ] **Step 2: Write the failing tests** in `processing/test_timebase.py`

```python
def test_identity_at_30(self):
    for n in (1, 3, 5, 45): self.assertEqual(scale_count(n, 30.0), n)
    self.assertEqual(scale_window(4.0, 30.0), 4.0)
    self.assertEqual(scale_rate(1.5, 30.0), 1.5)
    self.assertEqual(scale_accel(6.0, 30.0), 6.0)
def test_60fps(self):
    self.assertEqual(scale_count(3, 60), 6); self.assertEqual(scale_window(1.0, 60), 2.0)
    self.assertEqual(scale_rate(1.5, 60), 0.75); self.assertEqual(scale_accel(6.0, 60), 1.5)
def test_odd_rates(self):
    self.assertEqual(scale_count(5, 59.94), 10); self.assertEqual(scale_count(1, 25), 1)
def test_bad_fps_raises(self):
    for f in (0, -30, float("nan")): self.assertRaises(ValueError, ratio, f)
def test_take_fps_no_videos_falls_back(self):   # temp dir, empty; captures stderr
    self.assertEqual(take_fps(tmp), 30.0); self.assertIn("30", stderr)
def test_take_fps_reads_videos(self):           # writes two 5-frame 60 fps mp4s with cv2.VideoWriter
    self.assertEqual(take_fps(tmp), 60.0)
def test_take_fps_mixed_raises(self):           # camera_0 at 30 fps, camera_1 at 60 fps
    with self.assertRaisesRegex(ValueError, "camera_1.*60"): take_fps(tmp)
```

- [ ] **Step 3: Run the tests and confirm they fail**

Run: `~/.pyenv/versions/tennis-analysis-env/bin/python -m unittest test_timebase`
Expected: ImportError (no module `timebase`).

- [ ] **Step 4: Implement `processing/timebase.py`** with the interface above. Add `sys.path.insert(0, str(ROOT / "processing"))` to `process_take.py`. Add `CODE / "timebase.py"` to the inputs of the clean and calls stages in `stages()`, so changes to it trigger a rerun. Add `"--fps", f"{fps:g}"` to the calls and render commands.
- [ ] **Step 4b: Add a subprocess test to `test_process_take.py`:** run `process_take.py <fixture take> --dry-run` from the repo root and assert exit code 0, so a missing import fails the test. `take_fps` uses `cv2.CAP_PROP_FPS` per video, the same way `process_take.video_fps` did. In `process_take.py`, replace the warning text with: `"note: settings are converted from 30 fps; accuracy at {fps:g} fps has not been validated against labels"`.

- [ ] **Step 5: Run `test_timebase`, `test_process_take` and then the full suite.** Expected: all pass.

- [ ] **Step 6: Commit**: `feat: timebase converts 30 fps-tuned settings to any frame rate`

### Task 2: Frame-rate-aware bounce detection (`bounce_2d.py`)

**Files:**
- Modify: `processing/bounce_2d.py`
- Test: `processing/test_bounce_2d.py`

**Interfaces:**
- Consumes: `timebase.scale_count`, `scale_rate`, `scale_accel`.
- Produces:
  - `link_tracks(dets, fps: float = 30.0) -> list[np.ndarray]`
  - `detect_bounces(track, camera_id, fps: float = 30.0) -> list[Bounce2D]`
  - `detect_camera_bounces(mov, rallies, camera_id, fps: float = 30.0) -> list[Bounce2D]`

  `Bounce2D.t` stays in frames.

**Conversions**, from the constants at the top of `bounce_2d.py` with their current values unchanged:

| Setting | Conversion |
|---|---|
| `ACC_SIGMA_U`, `ACC_SIGMA_V` | `scale_accel` |
| `INIT_VEL_SIGMA`, `VY_MIN` | `scale_rate` |
| `MAX_GAP` (so the `MAX_GAP + 1` join gap at `:195` follows it), `MIN_TRACK`, `FIT_POINTS` | `scale_count` |
| `detect_bounces` speed baseline: the ±2-frame offsets in `range(2, n - 2)`, `v[i - 2]` and `v[i + 2]` (`:244-248`), as `d = scale_count(2, fps)`; the guard `n < 5` becomes `n < 2 * d + 1` | `scale_count` |
| `_end_dv`/`_start_dv` 3-point window (`:169, :175`) | `scale_count(3, fps)` |
| `MEAS_SIGMA`, `GATE_CHI2`, `NIS_BREAK`, `BOUNCE_RHOS`, `JOIN_RADIUS` | unchanged |
| true constants: the ±1-frame local-max test, `_intersect`'s ±1.0 root window (`:263`), the polyfit minimum of 3 points (`:259`), the `- 1` at `:109` | unchanged (they're about counting points or adjacent frames, not elapsed time) |

`_Q` becomes `_process_noise(fps)`, cached per fps. `_Track.__init__` takes the converted `INIT_VEL_SIGMA`. Pass `fps` to `_join_junctions` (which compares against `VY_MIN` at `:185-186`) and to `_end_dv`/`_start_dv` (for their window).

- [ ] **Step 1: Write the failing tests**

```python
def test_default_fps_unchanged(self):        # existing synthetic track: fps=30.0 result == no-arg result
    self.assertEqual(detect_bounces(tr, 0, fps=30.0), detect_bounces(tr, 0))
def test_same_bounce_found_at_60fps(self):  # one parabolic bounce, sampled at 30 and at 60 fps
    b30 = detect_bounces(track30, 0, 30.0); b60 = detect_bounces(track60, 0, 60.0)
    self.assertEqual((len(b30), len(b60)), (1, 1))
    self.assertAlmostEqual(b30[0].t / 30, b60[0].t / 60, delta=1 / 60)   # same moment in seconds
def test_slow_bounce_needs_scaled_vy_min(self):  # vertical speed 1.0 px/frame at 60 fps (= 2.0 at 30)
    self.assertEqual(len(detect_bounces(slow60, 0, 60.0)), 1)
    self.assertEqual(len(detect_bounces(slow60, 0, 30.0)), 0)  # wrongly read as 30 fps: missed
def test_gap_tolerance_scales(self):         # one track with a 5-frame detection gap at 60 fps
    self.assertEqual(len(link_tracks(dets_gap5, 60.0)), 1)
    self.assertEqual(len(link_tracks(dets_gap5, 30.0)), 2)
```
Build tracks with the existing `bouncing_track(frames=...)` helper (`test_bounce_2d.py:13`), extended with an fps-aware sample spacing if needed.

- [ ] **Step 2: Run `test_bounce_2d`.** Expected: the new tests fail with TypeError (unexpected `fps`).
- [ ] **Step 3: Implement the conversions above.**
- [ ] **Step 4: Run `test_bounce_2d` and then the full suite.** Expected: all pass.
- [ ] **Step 5: Commit**: `feat: bounce_2d thresholds follow the take's frame rate`

### Task 3: Frame-rate-aware rally splitting (`clean_rallies.py`)

**Files:**
- Modify: `processing/tools/clean_rallies.py`
- Create: `processing/test_clean_rallies.py`. Today `clean_rallies` is only tested indirectly, through `test_call_lines.py`.

**Interfaces:**
- Consumes: `timebase.scale_count`, `scale_rate`.
- Also: add `sys.path.insert(0, str(Path(__file__).resolve().parents[1]))` before `import timebase`.
- Produces:
  - `static_mask(d, fps: float = 30.0)`
  - `fast_frames(d, fps: float = 30.0)`
  - New: `find_rallies(seen: np.ndarray, fps: float = 30.0) -> list[tuple[int, int]]`. This moves out of `main()` unchanged in logic: the smoothing, `MIN_CAMS`, `segments`, the `MAX_GAP` merge, `MIN_LEN` and the `MIN_RALLY_CAMS` filter. `main()` calls it with the fps it already reads from argv.

**Conversions:**

| Setting | Conversion |
|---|---|
| `WIN`, `STILL_N`, `SMOOTH`, `MAX_GAP`, `MIN_LEN`, `fast_frames`'s look-ahead `k in (1, 2, 3)` (becomes `1..scale_count(3, fps)`), the static-spot `frames >= 30` | `scale_count` |
| `FAST_MIN`, `FAST_MAX` | `scale_rate` |
| `STILL_PX`, `MIN_CAMS`, `MIN_RALLY_CAMS`, the 0.10 share | unchanged |

- [ ] **Step 1: Write the failing tests**

```python
def test_find_rallies_30fps(self):    # 3 cams seeing the ball in frames 100..200 → one rally
    self.assertEqual(find_rallies(seen30, 30.0), [PINNED_30])   # PINNED_30 = value the pure move returns in Step 2
def test_find_rallies_60fps_same_seconds(self):  # same 3.3 s of play at 60 fps (frames 200..400)
    (s, e), = find_rallies(seen60, 60.0)
    self.assertLessEqual(abs(s - 2 * PINNED_30[0]), 1); self.assertLessEqual(abs(e - 2 * PINNED_30[1]), 1)
def test_short_rally_dropped_by_time(self):      # 0.7 s of play (21 / 42 frames): smoothing adds 2*SMOOTH → 41 / 82 < MIN_LEN 45 / 90
    self.assertEqual(find_rallies(short30, 30.0), []); self.assertEqual(find_rallies(short60, 60.0), [])
def test_fast_frames_scaled_speed(self):         # ball moving 4 px/frame at 60 fps (= 8 at 30 → fast)
    self.assertTrue(fast_frames(d60, 60.0)); self.assertFalse(fast_frames(d60, 30.0))
```
For step 2: write `test_find_rallies_30fps` against the current code first, by extracting `find_rallies` as a pure move and pinning whatever value it returns. Then add `fps`.

- [ ] **Step 2: Extract `find_rallies` as a pure move and pin the 30 fps test value.** Run `test_clean_rallies`: the 30 fps test passes and the 60 fps tests fail with TypeError.
- [ ] **Step 3: Add `fps` and the conversions.**
- [ ] **Step 3b: Add `test_script_runs_from_repo_root`:** a subprocess `clean_rallies.py <tmp analysis dir with a tiny detections.csv> 60` with `cwd` set to the repo root; assert exit code 0 and that `rallies.csv` exists.
- [ ] **Step 4: Run `test_clean_rallies` and then the full suite.** Expected: all pass.
- [ ] **Step 5: Commit**: `feat: rally splitting follows the take's frame rate`

### Task 4: Frame-rate-aware call logic (`line_judge.py`)

**Files:**
- Modify: `processing/line_judge.py`
- Test: `processing/test_line_judge.py`

**Interfaces:**
- Consumes: `timebase.scale_window`.
- Produces: `judge(bounces, mov, rallies, cals, mode="singles", ground_gap_max=..., air_votes_min=..., fps: float = 30.0)`. `judge` passes these windows down:

| Call | Window |
|---|---|
| `group_bounces` | `scale_window(4.0, fps)` |
| `agreement` | `scale_window(5, fps)` |
| `ground_check` | `scale_window(GROUND_WINDOW, fps)` |
| `air_votes` | `scale_window(AIR_WINDOW, fps)` |

The helper signatures don't change: they already take `window`.

- [ ] **Step 1: Write the failing tests**

```python
def test_air_ball_window_scales(self):   # single-cam bounce at t=100; other cam sees ball above horizon at frame 102 only
    self.assertEqual(judge(..., fps=60.0)[0].rejected, "air_ball")   # ±2 frames at 60 fps
    self.assertEqual(judge(..., fps=30.0)[0].rejected, "")           # ±1 frame at 30 fps
def test_grouping_window_scales(self):   # two cams' bounces 6 frames apart
    self.assertEqual(len(judge(..., fps=60.0)), 1); self.assertEqual(len(judge(..., fps=30.0)), 2)
```
Reuse the fixtures already in `test_line_judge.py` that the `air_votes` and `group_bounces` tests use.

- [ ] **Step 2: Run `test_line_judge`.** Expected: the new tests fail.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run `test_line_judge` and then the full suite.** Expected: all pass.
- [ ] **Step 5: Commit**: `feat: line_judge windows follow the take's frame rate`

### Task 5: Wire the frame rate through the calls stage

**Files:**
- Modify: `processing/tools/call_lines.py`: `run()` and `main()`.
- Test: `processing/test_call_lines.py`

**Interfaces:**
- Consumes: `timebase.take_fps`; the `fps` arguments from Tasks 2 and 4.
- Produces: `run(take_dir, calib_dir, mode=None, fps: float | None = None)`. `None` means `timebase.take_fps(take_dir)`. The fps is passed **as the keyword `fps=`** to `detect_camera_bounces` and `judge`, and the summary dict gains `"fps"`. `main()` takes `--fps`, which `process_take` always passes (Task 1).

- [ ] **Step 1: Write the failing tests**

```python
def test_run_reports_fps(self):           # existing fixture take (no videos)
    self.assertEqual(run(take, cal)["fps"], 30.0)      # fallback; stderr warns
def test_run_passes_fps(self):            # patch call_lines.detect_camera_bounces and call_lines.judge with mocks
    jg.return_value = []; dcb.return_value = []; run(take, cal, fps=60.0)
    self.assertEqual(dcb.call_args.kwargs["fps"], 60.0); self.assertEqual(jg.call_args.kwargs["fps"], 60.0)
```
- [ ] **Step 2: Run `test_call_lines`.** Expected: the new tests fail.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run `test_call_lines` and then the full suite.** Expected: all pass.
- [ ] **Step 5: Commit**: `feat: calls stage reads the take's frame rate`

### Task 6: Frame-rate-aware review, scoring and demo tools

**Files:**
- Modify: `eval/run_eval.py`: `match(..., tol=2.0)` and `score(..., tol=2.0)` keep their signatures; the call at line 267 passes `tol=scale_window(2.0, take_fps(take_dir))`.
- Modify: `processing/tools/review_calls.py`: `extract(..., half: int = HALF)` and `_match(..., tol: float = TOL)` gain parameters, replacing their direct use of the globals (`:99, :127-137, :145`). `make_server` and `--extract-only` compute `half = scale_count(HALF, fps)` and `tol = scale_window(TOL, fps)` from `take_fps`, pass them in, and use the scaled `half` in the page text (`:216`).
- Modify: `processing/tools/render_demo.py`: takes `--fps` (passed by `process_take`; falls back to `take_fps`). `FPS` becomes that value and `MARKER_FRAMES` becomes `scale_count(30, fps)`.
- Test: `processing/test_run_eval.py` and `processing/test_review_calls.py`.

**Interfaces:**
- Consumes: `timebase.take_fps`, `scale_window`, `scale_count`.

- [ ] **Step 1: Write the failing test**

```python
def test_score_60fps_tolerance(self):   # label 3.5 frames from its event
    self.assertEqual(score(df, labels, tol=scale_window(2.0, 60))["n_matched"], 1)
    self.assertEqual(score(df, labels, tol=2.0)["n_matched"], 0)
```
Add a `test_review_calls` case: `_match(..., tol=4.0)` matches a label 3.5 frames away and `tol=2.0` doesn't; `extract(..., half=10)` writes 21 frames per camera.

- [ ] **Step 2: Run both test modules.** Expected: the new tests fail.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit**: `feat: review, scoring and demo follow the take's frame rate`

### Task 7: Prove 30 fps is unchanged and record the 60 fps behaviour

**Files:**
- Modify: `docs/0915-demo-results.md`: a short "Frame rate" note.
- Modify: the comments on the converted constants: "tuned at 30 fps; converted by timebase".

- [ ] **Step 1: Rerun from the clean stage on the three labelled takes**

```bash
for t in 10-58-29 11-05-57 11-18-43; do
  ~/.pyenv/versions/tennis-analysis-env/bin/python processing/tools/process_take.py 2026-09-15/$t --from clean --no-render
done
```

- [ ] **Step 2: Byte-compare against the baseline**

```bash
for t in 10-58-29 11-05-57 11-18-43; do a=recordings/2026-09-15/$t/analysis
  for f in moving.csv rallies.csv static_spots.csv calls.csv; do cmp $a/$f $a/pre-fps/$f || echo "DIFF $t/$f"; done; done
~/.pyenv/versions/tennis-analysis-env/bin/python eval/run_eval.py --takes 10-58-29 11-05-57 11-18-43 --out /tmp/claude-1000/report-post-fps.md && cmp /tmp/claude-1000/report-post-fps.md eval/report.md.pre-fps
```
Expected: no output, and exit 0. Any difference blocks the merge: find which conversion isn't exactly 1.0 at 30 fps.

- [ ] **Step 3: Record the 60 fps effect (for information only, no pass/fail).** Run `process_take.py --from clean --no-render` on 07-06-25 and 07-57-27. Compare rally and event counts against their `pre-fps/` copies from Task 1 Step 1b, and note them in `docs/0915-demo-results.md`. The clips are too short to score.
- [ ] **Step 4: Update the constant comments and the doc note.** Run the full suite again.
- [ ] **Step 5: Commit**: `docs: frame-rate conversion verified byte-identical at 30 fps`
