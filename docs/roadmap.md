# Roadmap — From Detection to Line Calls

Last updated: 2026-12-03 (rev 2: synced with MacBook work through `b75051c`)

## Goals

1. **Track the ball across cameras reliably** — one ball identity across all 6 views.
2. **Estimate the ball's 3D position** (court coords, see `camera-positions.md`:
   X = sideline-to-sideline, Y = up, Z = baseline-to-baseline).
3. **≥ 70% line-call accuracy (in/out)** — measured on a labeled bounce set (see Phase 0).

## Where We Are

| Capability | Status | Gap to goals |
|---|---|---|
| Camera app `cameras_cpp` (libcamera + uvgRTP) | ✅ 1280×720 @ **60fps**, 5 Mbps | 90fps impossible on the Pi Zero 2 W encoder |
| Gain/exposure runtime control | ⚠️ Legacy C app only | **Missing in `cameras_cpp`** — regression |
| Sensor capture timestamps (`capture_ns` in SEI) + central SNTP | ✅ | Clock-offset accuracy between Pis not yet measured |
| Synchronizer (eager / median / timestamp-grid) | ✅ | — |
| Synchronized recording (frame N = same instant in all files) | ⚠️ | **Records at display rate (30fps), not 60fps.** Exact `capture_ns` discarded |
| YOLO26s v2 detector | ✅ P 0.915 / R 0.832, 20ms @1280 | Nearside-only training data |
| Per-camera Kalman tracker (2D, pixels) | ✅ | No cross-camera identity, no 3D |
| Recordings | ✅ 10 sessions, 9.7 GB | Only 2026-09-15 is synchronized (7 takes, 30fps) |
| v3 dataset | 🟡 29,607 frames extracted, unlabeled | Needs sampling + labeling |
| Camera calibration (intrinsics/extrinsics) | ❌ | **Blocks 3D entirely** |
| Court calibration (2D: homography + lens terms, 09-15) | ✅ all 6 cams < 2.4 px RMS (`calibration/2026-09-15/`) | Ground plane only; no K/R/t for 3D |
| Triangulation / 3D tracking | ❌ | Goals 1 + 2 |
| Bounce detection, in/out decision | 🟡 2D demo on 09-15 (`docs/0915-demo-results.md`): per-camera Kalman bounces → court → IN/OUT, held-out takes run | Accuracy unmeasured (no labels); 30–37% single-camera; racket hits leak; near/far alignment unverified |
| Evaluation harness / ground truth | 🟡 | Review page (`review_calls.py`) and scorer (`eval/run_eval.py`) prototyped on 2026-09-15. No labels yet |

**Update 2026-12-07:** a rough end-to-end 2D line-calling demo now runs on 09-15
(see `docs/0915-demo-results.md`); the review page and scorer now exist (see "How to label and score" in
`docs/0915-demo-results.md`); the next step is labelling the held-out takes to get a first accuracy number.

**Summary:** capture, sync, and 2D perception are in place. Calibration,
triangulation, bounce, and line decisions are still missing, and that is
where all three goals live. One urgent fix first: recording at full frame rate.

### Recordings inventory

| Session | Takes | Size | Sync | Notes |
|---|---|---|---|---|
| 2026-02-12, 02-21, 02-22, 02-23 | — | small | ❌ | Early tests |
| 2026-05-19, 05-26 | — | 2.8 GB | ❌ | v2/v3 training source (legacy C app, 90fps) |
| 2026-08-10, 09-08 | 1 / 5 | 220 MB | ❌ | `cameras_cpp` bring-up |
| 2026-09-09 | 5 | 2.7 GB | ❌ | Frame counts differ per camera (pre grid-recording); some takes net cams only |
| **2026-09-15** | **7** | **2.6 GB** | **✅** | Equal frame counts across all 6 cams. **30fps.** Best current eval candidate |

## Key Insights

1. **Recording throws away half the frames.** The recorder is driven by the display
   tick (`display_fps = 30`, `processing/main.py:38`), so synchronized recordings are
   30fps even though cameras send 60fps. At 30 m/s a ball moves **~1m between
   frames** at 30fps (vs ~50cm at 60fps). Bounce localization depends on this.
   **Fix before recording the eval set** (Phase 2).
2. **Keep exact capture times.** The grid recorder snaps frames to slots and drops
   `capture_ns`. Cameras free-run, so frames in a group can still be up to ±½ slot
   apart (±8ms at 60fps ≈ ±25cm at 30 m/s). To triangulate precisely, interpolate
   each camera's 2D track to a common time, which needs per-frame `capture_ns`.
   Write a small per-camera sidecar with it (the old CSV, but alongside grid recording).
3. **Go offline first.** All three goals can be hit on recordings with no real-time
   budget: YOLO on every frame of every camera is 6 × 60fps × 20ms ≈ 7.2× slower than
   real-time — fine for a few rallies. Real-time work (async, pre-filter) comes
   after the accuracy target is reached.
4. **The pre-filter plan conflicts with 3D.** It spends the 50 inf/s GPU budget on a
   *single* "ball-cam". Triangulation needs **≥ 2 cameras detecting at the same
   instant**. The real-time design should change to ROI crops around the projected
   3D prediction, batched across cameras (Phase 6).
5. **Define "70% accuracy" carefully.** Most bounces land far from any line, so
   "always in" can score > 70% overall. Report accuracy on **all bounces** *and* on
   **close calls (< 30cm from a line)**.
6. **Multi-view tolerates the detector's recall.** Each half-court is seen by 3
   cameras. With R = 0.83 per camera and independent misses, P(≥ 2 of 3 detect)
   ≈ 0.92. v2 may already be good enough to start; retrain on evidence.
7. **Restore gain/exposure in `cameras_cpp`.** Lighting changes between sessions;
   we need this for consistent footage across eval and training recordings.

## Phases

### Phase 2 — Finish time alignment (≈ 2–3 days) — *do first, it's mostly done*

Already done (MacBook, 2026-09-01 → 09-15): SEI `capture_ns`, central SNTP,
synchronizer strategies, grid-synchronized recording.

Remaining:
- [x] **Record at camera rate (60fps)** — *code done, needs a live check.* The real
  cause was the grid slot size coming from a hardcoded 30fps in `stream_receiver.py`.
  Now: 60fps default (`--stream-fps` to override), every grid group is recorded,
  the MP4 fps equals the slot rate, and only the newest group per tick goes to the
  display and detector. Recording with `eager`/`median` warns that it is display-rate.
  Grid tolerance is now ±½ slot, so a slow camera leaves gaps instead of shifting frames.
  **Use `--sync-strategy grid` when recording.**
- [x] **Per-frame `capture_ns` sidecar**: `camera_<id>_<pos>.capture_ns.csv`
  (frame_idx, capture_ns; empty = missing frame). Gap rate per camera printed on stop.
- [x] **Pi clocks synced to this machine** (2026-12-03): dev config pointed the Pis
  at the court IP; fixed and redeployed. All 6 track `192.168.18.46` within a few µs.
  Check anytime with `python processing/camera_status.py` or the status page
  (`docs/operator-connectivity-plan.md`).
- [ ] **Live check:** record ~30s with all 6 Pis using `--sync-strategy grid` and
  confirm ~60 frames/s and a gap rate under 10% per camera. An old code comment said
  cam1/cam4 cap at 30fps; if so, they will show about 50% gaps.
- [ ] **Measure sync accuracy.** Film one shared visual event (LED flash or phone
  screen flash, clap board) with all 6 cameras and compare `capture_ns` of the first
  frame showing it. Target: ≤ 2ms offset between Pis.
- [ ] Gain/exposure commands in `cameras_cpp` (insight #7).
- Old unsynced sessions: estimate offsets only if needed. Prefer recording new
  eval sessions with the fixed recorder.

### Phase 0 — Ground truth + evaluation harness (≈ 3–4 days)

- Record a fresh **60fps synchronized** eval session (after the Phase 2 fixes):
  checkerboard pass for calibration (Phase 1) + rallies with many close bounces.
  Until then, prototype the harness on 2026-09-15.
- For each bounce, label: bounce frame, in/out (human call from video),
  approximate distance to the nearest line.
- Target: ~200 bounces, including ≥ 50 close calls. Store as
  `eval/bounces.json` (session, take, frame, call, line, distance_bucket).
- `eval/run_eval.py`: run pipeline → predicted bounces → match to ground truth by
  time → report accuracy (all / close), bounce-detection recall, 3D error.
- Label 2D ball centers on ~100 synchronized frame groups → reprojection-error check.

### Phase 1 — Camera calibration (≈ 3–5 days)

- **Intrinsics** per camera: checkerboard/ChArUco, `cv2.calibrateCamera`. The 135°
  lenses (pi-camera-0, 4, 5) need the **fisheye** model. Target RMS < 0.5px.
  Calibrate at the capture resolution (1280×720).
- **Extrinsics** per camera: click court-line intersections (3D coords in
  `camera-positions.md`) → `cv2.solvePnP`. ≥ 6 well-spread points per view.
- Validation: overlay projected court lines on video; reprojection error < 2px.
- Output: `calibration/<session>/cam<N>.json` (K, dist, R, t). Recalibrate
  extrinsics every session.
- New module: `processing/calibration.py` + click-to-label tool.

### Phase 3 — Multi-view 3D tracking, offline (≈ 1–1.5 weeks) → Goals 1 & 2

- YOLO on all frames of all cameras → per-camera 2D tracks (existing tracker).
- Interpolate 2D tracks to common timestamps using `capture_ns` (insight #2).
- **Triangulate**: undistort → DLT over all cameras that see the ball; RANSAC over
  camera subsets to reject false detections; drop points with reprojection > ~5px.
- **3D tracker**: Kalman filter in court coords (position + velocity, gravity in
  the motion model). One 3D track projected into every view = cross-camera identity.
- **Re-association**: gate 2D detections by the projected 3D prediction (handles
  handoffs between views → goal 1).
- New modules: `processing/triangulation.py`, `processing/tracker_3d.py`.
- Exit criteria: median 3D error < 10cm on labeled frames; 3D track continuous
  through camera handoffs on ≥ 90% of rallies.

### Phase 4 — Bounce detection + line calling (≈ 1 week) → Goal 3

- Segment the 3D trajectory at bounces: Y near 0 + vertical velocity sign flip.
- Fit ballistic arcs (gravity + drag) before and after the bounce; intersect with
  the ground plane → contact point. Arc fitting matters more than frame picking
  (ball travels ~50cm per frame at 60fps).
- In/out: IN if any part of the ball touches the line. Lines are part of the
  court, 5cm wide, ball radius ≈ 3.3cm. Compare the contact point to the relevant
  region (serve box vs rally, singles vs doubles).
- Output per bounce: call, contact (X, Z), distance to line, confidence.
- New module: `processing/line_judge.py`.
- Exit criteria: ≥ 70% on Phase 0 eval (all bounces **and** close calls).

### Phase 5 — Detector improvement, driven by evidence (parallel, ≈ 1–2 weeks)

- Use Phase 0/3 failures to choose what to label from the v3 pool (far-court,
  net-cam far side, motion blur near bounces). Include `cameras_cpp` 60fps footage —
  the encoder/bitrate changed since v2's training data.
- Sample 3–4k frames from the 29,607. Restore an upload path to Label Studio
  (`upload_to_labelstudio.py` was deleted).
- Quick win first: per-camera conf + unsharp preprocessing
  (`preprocessing-findings.md`).
- Retrain per `ball-detection-retraining-v3.md`.

### Phase 6 — Real-time (after the accuracy target is met)

- Async detector worker (`async-detector-refactor.md`) — tick is now 16.7ms at 60fps.
- Replace single-ball-cam scheduling with **3D-predicted ROI crops**, batched
  across cameras. Benchmark with `bench_yolo.py`.
- Keep the CPU pre-filter for (re)acquisition when no 3D track exists.
- Live path uses `TimestampGridSynchronizer`.

## Critical Path

```
Phase 2 fixes (60fps rec, capture_ns, sync check)
        │
        ▼
Record eval session ──► Phase 0 (labels + harness) ──┐
        │                                            │
        └──────────► Phase 1 (calibration) ──────────┼─► Phase 3 (3D) ─► Phase 4 (line calls) ─► 70% ✓ ─► Phase 6
                                                     │        ▲
                     Phase 5 (detector, parallel) ───┴────────┘
```

Rough total to the first 70% measurement: **~4–5 weeks**, offline.

## Risks & Open Questions

| Risk | Mitigation |
|---|---|
| Pi clock offset larger than expected | Phase 2 flash test; if > 2ms, estimate per-camera offsets from triangulation residuals |
| 30fps recordings too coarse for bounces | Fix the recorder (Phase 2) before recording eval data |
| Net-camera FOV inadequate (`camera-test-log.md`) | Verify every line is seen by ≥ 2 cameras before recording eval |
| Ball ~2px wide on 135° baseline cams at far end | Rely on nearer cameras; unsharp + per-camera conf; P2 head in v3 |
| Detector false positives (heads, shoes, lights) | RANSAC triangulation + 3D gating |
| Bounce between frames | Arc fitting (Phase 4) |
| Wifi bandwidth for 6 × 5 Mbps | See `wifi-bandwidth.md`; black-frame gaps are detectable via the grid synchronizer |

## Changes to Existing Plans

- `frame-accurate-sync.md` → **implemented** (SEI). Remaining: 60fps recording,
  `capture_ns` sidecar, accuracy test.
- `async-detector-refactor.md`, `cpu-pre-filter-plan.md` → **deferred to Phase 6**;
  latency numbers assume 90fps and need updating for 60fps; scheduling to be
  redesigned around multi-camera ROI crops.
- `ball-detection-retraining-v3.md` → **Phase 5**, scope driven by eval failures.
