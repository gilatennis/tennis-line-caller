# Cross-Camera Crop Seeding Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** When some cameras track the ball, place crops on the cameras that don't, at the ball's projected position, so crops find the ball without waiting for a full-frame search. Then measure whether that lifts moving-ball detections kept to the pass mark, and how far full-frame searches can be cut (which is where the speed comes from).

**Architecture:** (1) `CameraPose` per camera: focal length and pose fitted to the existing court calibration (homography + radial k1) with `cv2.solvePnP` (IPPE) over a focal grid; no new calibration session. (2) `Seeder`: from other cameras' predicted ball positions it triangulates (two consistent rays) or, with one ray, samples it over plausible ball heights inside the court box, and projects into the target camera as crop centres. (3) Offline gate on recorded detections before any GPU work. (4) `CropsSeeded`, a `CropsRoundRobin` whose untracked cameras get seeded crops. (5) Experiment on the tuning take.

**Tech Stack:** Python 3, NumPy, OpenCV (`solvePnP`, `Rodrigues`), pandas, PyTorch torch-graph fp16 for the runs, pytest.

**Spec:** `docs/speed-benchmark.md` ("Reduced-size search and one side", "Next options" 1), `docs/roadmap.md` Phase 1 and Phase 6, and this conversation's feasibility probe on 2026-12-18 (scratch, not committed): poses fitted this way put the net cameras at ~1 m and the baselines at ~3 m, 16.5 m back; court-plane fit median 1.5–13 px; a ball triangulated from two cameras reprojects into a third with median 16 px error (cameras 0–4: 8–19 px; camera 5: 343 px, unexplained).

## Global Constraints

- Python env: `~/.pyenv/versions/tennis-analysis-env/bin/python`.
- Never use take `2026-09-15/09-20-36`. Calibration: `calibration/2026-09-15/cam<N>.json`.
- Tuning take `2026-09-15/10-58-29` only; held-out `11-05-57`, `11-18-43` only for a setting that passes.
- Budget: 60 six-camera sets/s. Backend `torch-graph`, `--fp16`.
- Pass mark: moving-ball detections kept ≥ 98%; against `full` at 1280 on the same take, precision and call accuracy each drop ≤ 1 point, real bounces kept ≤ 2 points.
- World frame: court metres `(x, h, z)`, `h` = height above the court, up positive; the court plane is `h = 0` and `(x, z)` are the calibration's court coordinates.
- Seeding must not change `calibration/` files, the reference `analysis/detections.csv`, or labels.
- Long command output goes to a file in the plan's workspace; read its tail.

## Review Focus

1. Mirror/handedness: `solvePnP` on `(x, 0, z)` puts the camera at negative `y`; heights must come out positive and `project(ray(uv) at any depth) == uv` (Task 1 tests).
2. Points behind a camera or outside its image must produce no seed, not a wrapped-around pixel (Task 2 test).
3. Near-parallel rays (cameras 3 and 4 face the same half from close together) triangulate badly in depth; pairs under `min_angle_deg` must not seed (Task 2 test).
4. Seed crops add GPU work exactly when acquisition is weakest; `max_seed_total` per set must cap it so a set never balloons (Task 4 test).
5. A camera tracking the wrong object (a quarter of one-side misses) gets no seed unless `seed_tracked` is on and the triangulated point is far from all its tracks (Task 4 test).

---

### Task 1: Camera poses from the court calibration

**Files:**
- Create: `linecaller/core/camera_pose.py`
- Test: `tests/test_camera_pose.py`

**Interfaces:**
- Consumes: `calibration.load_calibration(path) -> CameraCalibration` (`H`, `k1`, `k2`, `center`, `image_size`), `calibration.image_to_court`, `calibration.undistort`, `calibration._distort`.
- Produces: `CameraPose` dataclass (`camera_id: int`, `f: float`, `R: np.ndarray (3,3)`, `t: np.ndarray (3,)`, `cal: CameraCalibration`, `plane_rms_px: float`) with
  - `centre -> np.ndarray (3,)` camera position in world `(x, h, z)`;
  - `ray(uv) -> (origin (3,), unit direction (3,))` for one distorted pixel;
  - `project(X: np.ndarray (N,3)) -> np.ndarray (N,2)` distorted pixels, NaN where behind the camera or outside the image;
  - `fit_pose(cal, f_range=(450, 1300)) -> CameraPose`: court-plane sample points from an image grid (25 × 15) through `image_to_court`, kept within |x| < 12, |z| < 25; focal grid step 5 then step 0.5 around the best; `cv2.SOLVEPNP_IPPE` on undistorted pixels; best = lowest median reprojection; world `h` = −solvePnP `y` (store `R` already flipped so `R @ X + t` takes `(x, h, z)`).
  - `load_poses(session_dir) -> dict[int, CameraPose]`.

- [ ] **Step 1: Write the failing tests**

```python
def test_fit_recovers_a_synthetic_camera():
    cal, f, centre = synthetic_calibration(f=700.0, centre=(6.0, 1.0, 0.2), look_at=(0.0, 0.0, 8.0))
    pose = fit_pose(cal)
    assert abs(pose.f - f) / f < 0.01 and np.linalg.norm(pose.centre - centre) < 0.05


def test_ray_and_project_round_trip():
    pose = fit_pose(synthetic_calibration(f=700.0, centre=(0.0, 3.0, 17.0), look_at=(0, 0, 0))[0])
    o, d = pose.ray((500.0, 300.0))
    for depth in (5.0, 20.0):
        assert np.allclose(pose.project((o + depth * d)[None])[0], (500.0, 300.0), atol=0.5)


def test_behind_the_camera_projects_to_nan():
    pose = fit_pose(synthetic_calibration(f=700.0, centre=(0.0, 3.0, 17.0), look_at=(0, 0, 0))[0])
    assert np.isnan(pose.project(np.array([[0.0, 1.0, 30.0]]))).all()


def test_real_rig_poses_are_plausible():
    poses = load_poses(REPO_ROOT / "calibration" / "2026-09-15")
    for c, p in poses.items():
        assert 0.5 < p.centre[1] < 4.0, c  # heights above the court
        assert p.plane_rms_px < 20.0, c
    for c in (1, 2, 3, 4):
        assert 5.0 < abs(poses[c].centre[0]) < 7.0  # net posts
```

`synthetic_calibration(f, centre, look_at)` is a test helper: builds `K`, `R`, `t` for a camera at `centre` (world `(x, h, z)`) looking at `look_at`, then the court-to-image homography `H = K [R[:, 0], R[:, 2], t]` (the court plane is `h = 0`, so `(x, z, 1)` maps through the x and z columns), with `k1 = k2 = 0`, `center = (640, 360)`, `image_size = (1280, 720)`, and returns `(CameraCalibration, f, np.array(centre))`. Real-rig test skips if the calibration folder is missing.

- [ ] **Step 2: Run to verify they fail**

Run: `~/.pyenv/versions/tennis-analysis-env/bin/python -m pytest tests/test_camera_pose.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'linecaller.core.camera_pose'`

- [ ] **Step 3: Implement `camera_pose.py`**

- [ ] **Step 4: Run the tests and print the rig table**

Run: the pytest command above → all PASS. Then print `camera_id, f, centre, plane_rms_px` for the six real poses into the workspace.
Expected: within ±1 m of `docs/camera-positions.md`'s table.

- [ ] **Step 5: Commit**

```bash
git add linecaller/core/camera_pose.py tests/test_camera_pose.py
git commit -m "feat(core): camera poses fitted to the court calibration"
```

### Task 2: The seeder

**Files:**
- Create: `linecaller/speed/seeding.py`
- Test: `tests/test_speed_seeding.py`

**Interfaces:**
- Consumes: `CameraPose` (`ray`, `project`) from Task 1.
- Produces: `Seeder(poses: dict[int, CameraPose], crop: int = 384, max_crops: int = 3, max_gap_m: float = 0.5, min_angle_deg: float = 5.0, h_range: tuple[float, float] = (0.0, 4.0), court_box: tuple[float, float] = (8.0, 15.0))` with `seeds(obs: dict[int, list[tuple[float, float]]], cam: int) -> list[Seed]`, where `Seed = (x: float, y: float, kind: str)` and `kind` is `"tri"` or `"ray"`. `obs` holds other cameras' ball positions (never `cam`'s own).
  - **Triangulated:** every pair of observations from two different cameras whose rays meet at ≥ `min_angle_deg`, closest-approach gap ≤ `max_gap_m`, midpoint height in `h_range` and |x| ≤ `court_box[0]`, |z| ≤ `court_box[1]`; project into `cam`; drop NaN; merge points closer than `crop / 2` (keep the one with most supporting pairs); return up to `max_crops`, most supported first.
  - **Single ray** (only when there's no triangulated seed): for each observation, sample its ray at 50 points across the stretch where height is in `h_range` and inside the court box; project into `cam`; keep in-image points; place centres along that polyline `0.75 × crop` apart. A ray needing more than `max_crops` centres is too uncertain and gives none. Return up to `max_crops` in total.

- [ ] **Step 1: Write the failing tests** on a synthetic three-camera rig (the Task 1 helper; cameras at the near baseline and the two near net posts, all looking at `(0, 0, 6)`):

```python
def test_two_cameras_triangulate_into_the_third():
    ball = np.array([1.0, 1.2, 5.0])
    s = Seeder(rig, crop=384).seeds(obs_of(ball, cams=(0, 1)), cam=2)
    assert len(s) == 1 and s[0][2] == "tri" and dist(s[0], rig[2].project(ball[None])[0]) < 2.0


def test_one_camera_seeds_along_its_ray_and_covers_the_ball():
    ball = np.array([-2.0, 0.8, 9.0])
    s = Seeder(rig, crop=384, max_crops=3).seeds(obs_of(ball, cams=(0,)), cam=1)
    assert 1 <= len(s) <= 3 and all(k == "ray" for *_, k in s)
    assert min(dist(p, rig[1].project(ball[None])[0]) for p in s) <= 192


def test_inconsistent_pair_gives_no_triangulated_seed():
    obs = {0: obs_of(np.array([1.0, 1.0, 5.0]), (0,))[0], 1: obs_of(np.array([-3.0, 1.0, 10.0]), (1,))[1]}
    assert all(k != "tri" for *_, k in Seeder(rig).seeds(obs, cam=2))


def test_near_parallel_rays_do_not_triangulate():
    s = Seeder(rig, min_angle_deg=90.0).seeds(obs_of(np.array([1.0, 1.2, 5.0]), cams=(0, 1)), cam=2)
    assert all(k != "tri" for *_, k in s)


def test_ball_outside_the_target_view_gives_no_seed():
    ball = np.array([0.0, 1.0, 22.0])  # behind camera 0's baseline position
    assert Seeder(rig).seeds(obs_of(ball, cams=(1, 2)), cam=0) == []
```

`obs_of(ball, cams)` projects a 3D point into each listed camera: `{c: [tuple(rig[c].project(ball[None])[0])]}`.

- [ ] **Step 2: Run to verify they fail**

Run: `~/.pyenv/versions/tennis-analysis-env/bin/python -m pytest tests/test_speed_seeding.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'linecaller.speed.seeding'`

- [ ] **Step 3: Implement `Seeder`.**

- [ ] **Step 4: Run to verify they pass**, plus `tests/test_camera_pose.py`.

- [ ] **Step 5: Commit**

```bash
git add linecaller/speed/seeding.py tests/test_speed_seeding.py
git commit -m "feat(speed): seed crops from other cameras' ball positions"
```

### Task 3: Offline seed coverage gate (CPU only)

**Files:**
- Create: `linecaller/tools/seed_check.py`
- Test: `tests/test_seed_check.py`

**Interfaces:**
- Consumes: `Seeder`, `load_poses`, `speed_bench.moving_reference`, `crops.crop_box`.
- Produces: `coverage(moving: pd.DataFrame, poses, crop: int, max_crops: int, frames: set[int] | None) -> pd.DataFrame` with one row per (camera, frame) moving detection that has ≥ 1 other camera's moving detection on the same frame: `camera_id, frame, kind ("tri" | "ray" | "none"), n_seeds, covered (bool)`. `covered` = the detection lies inside any seed's crop box (`crop_box(x, y, crop, 1280, 720)`). CLI: `python -m linecaller.tools.seed_check <take> [--crop 384] [--max-crops 3] [--near-bounces]` prints per-camera and overall coverage split by kind, and writes `eval/bench/seed_check.md`.

- [ ] **Step 1: Write the failing test**: a synthetic three-camera `moving` frame built with `obs_of` (one ball, frames 0–9) gives `covered.all()` and `kind == "tri"` for every row; dropping camera 1's rows gives `kind == "ray"` for camera 2.
- [ ] **Step 2: Run to verify it fails** (`ModuleNotFoundError`).
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the gate on the tuning take** with `--near-bounces` (±5 frames of a label, as the pass mark) and without.
  Gate C: covered ≥ 95% on `tri` rows and ≥ 85% on `ray` rows near bounces, with median `n_seeds` ≤ 3, on every camera with ≥ 50 rows.
  - **If camera 5 alone fails:** that's the probe's 343 px outlier. Investigate first, by comparing its `plane_rms_px` and refitting with a narrower `f_range`. If it still fails, continue with camera 5 excluded from seeding (it keeps round-robin search) and record that.
  - **If cameras 0–4 fail:** stop and write up. Seeding then needs Phase 1's proper calibration (checkerboard intrinsics), and the user decides on that session.
- [ ] **Step 5: Commit** (`seed_check.py`, test, `eval/bench/seed_check.md`).

### Task 4: `CropsSeeded` strategy

**Files:**
- Modify: `linecaller/speed/strategies.py`, `linecaller/tools/speed_bench.py` (`build_strategy`, `params`, run CLI, `STRATEGIES`)
- Test: `tests/test_speed_strategies.py`

**Interfaces:**
- Consumes: `Seeder.seeds`, `_Tracks.crop_centres(f, limit)` (each camera's predicted positions at frame `f`, computed before this set's detections).
- Produces: `CropsSeeded(det_full, det_crop, seeder, crop=384, reacquire_every=1, full_per_set=1, max_seed_total=6, seed_tracked=False, **kw)`, subclass of `CropsRoundRobin`.
  - At each step, `obs` = every camera's `crop_centres(f, max_tracks)` taken before detection.
  - Each camera with no live track and not given a full-frame search this set gets `seeder.seeds({k: v for k, v in obs.items() if k != c}, c)` as crop centres.
  - With `seed_tracked`, a tracked camera also gets a `"tri"` seed that is more than `gate_px` from all its predictions.
  - Seeds are handed out in camera round-robin order until `max_seed_total` per set is reached.
  - `stats()` adds `seed_crops`.
  - CLI: `--strategy crops_seeded`, `--max-seed-crops` (default 3), `--max-seed-total` (6), `--seed-tracked`. Poses come from `calibration/2026-09-15`.

- [ ] **Step 1: Write the failing tests** (synthetic rig from Task 2, `FakeDetector`, frames drawn with the ball at each camera's projection):
  - `test_untracked_camera_gets_a_crop_at_the_triangulated_ball`: cameras 0 and 1 already track the ball. Camera 2 has none, and its `reacquire_every` is set high so no full-frame search runs. After one step, camera 2's output has the ball within 3 px, and `full.calls == []`.
  - `test_seed_total_is_capped_per_set`: with `max_seed_total=2` and three untracked cameras, at most 2 seed crops are sent (`stats()["seed_crops"] == 2`).
  - `test_seed_tracked_adds_a_crop_only_when_the_track_is_elsewhere`: camera 2 tracks a static blob 400 px from the ball. With `seed_tracked=True` it gets the ball; with `False` it doesn't.
- [ ] **Step 2: Run to verify they fail** (`ImportError: cannot import name 'CropsSeeded'`).
- [ ] **Step 3: Implement**, reusing `CropsRoundRobin.step` through `_extra_crops` plus a pre-step hook that snapshots `obs`; no copy of `step`.
- [ ] **Step 4: Run all speed tests** (`tests/test_speed_*.py tests/test_camera_pose.py`) → all PASS.
- [ ] **Step 5: Commit** (`feat(speed): crops_seeded strategy`).

### Task 5: The experiment and the write-up

**Files:** Modify `docs/speed-benchmark.md`, `docs/roadmap.md`; create `eval/bench/*.md`.

- [ ] **Step 1: Grid on 10-58-29**, all `--fp16 --crop 384 --strategy crops_seeded`:
  - `--reacquire-every` 1, 2, 4 and 8, each with `--max-seed-crops 3 --max-seed-total 6`;
  - then the best of those with `--seed-tracked`.
  - Name the runs `sd_r<R>[_st]` and score each.
- [ ] **Step 2: Gate D:** pick the fastest setting at ≥ 60 sets/s that meets the pass mark. If none passes, report the best moving-ball kept against `rr_c384_r1` (74.1%) and against speed, then go to Step 4.
- [ ] **Step 3: Held-out check and one side** (only if Gate D passed):
  - Run the winner and `full` on 11-05-57 and 11-18-43, and score both.
  - Also run the winner with `--cams 0 1 2`.
- [ ] **Step 4: Write up:**
  - In `docs/speed-benchmark.md`, add a "Cross-camera seeding" section: the pose table, the Gate C coverage, the grid table (sets/s, p50, seed crops per set, moving kept, calls) and the decision.
  - Update the roadmap's Phase 6 bullet. Phase 1's homography-derived poses are now a stopgap; the checkerboard calibration is still needed for 3D accuracy.
- [ ] **Step 5: Commit** (`docs: cross-camera seeding results`).
