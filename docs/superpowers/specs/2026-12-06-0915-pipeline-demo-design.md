# End-to-end line-calling demo on 2026-09-15 footage — design

> Historical (executed, frozen 2026-12-08). Current: `docs/line-calling.md`, `docs/roadmap.md`.

Date: 2026-12-06 · Status: draft for approval (builder check done)

## Intent

Prove the whole chain works on footage we already have, before investing in the
accurate system: **video → ball detections → bounces → court position → in/out
call**, with output you can watch and judge. Rough is fine; every stage must exist
and hand real data to the next. Accuracy, a new 60fps recording, and the 3D route
(roadmap Phases 1/3/4) come later and should be able to reuse the parts built here.

## Goals

1. Per-camera court calibration for the 09-15 session, from clicked court points.
2. Automatic bounce detection (no hand labels in the loop) using a Kalman filter on
   each camera's 2D ball track.
3. Each bounce mapped to court coordinates and called IN/OUT.
4. Output a person can watch: overlay video, top-down court map, calls CSV.
5. An honest "how wrong are we" signal without ground truth: per-camera
   calibration error and cross-camera disagreement on each bounce position.

## Non-goals

- Real-time / live pipeline (`processing/main.py` is not touched).
- 3D triangulation or 3D tracking.
- Checkerboard lens calibration.
- Detector retraining.
- Meeting the 70% accuracy target (we will report a first number if the review
  step is done, but it is not an exit criterion).

## Anti-goals (a failure even if it runs)

- Hiding error: the demo must show where cameras disagree, not just pretty calls.
- Tuning thresholds until 10-58-29 looks good with nothing to check it against.
- Code that can't be reused by the later 3D route (calibration format and court
  model must be shared modules, not one-off scripts).

## Data and what we know about it

- Session `recordings/2026-09-15`. Start with take **10-58-29** (6 cameras, 11,440
  frames each, 30fps, frame-index aligned; bounce timing agrees to the frame
  *within* each court half). Then 11-05-57 and 11-18-43.
- **Near-half vs far-half alignment is unverified** (no bounce is seen by both
  halves). Each half is treated as its own time base: grouping and the agreement
  check only combine cameras of the same half (near: 0, 1, 2; far: 3, 4, 5). The demo
  uses frame index as a shared timeline and says so; bounces near the net are
  flagged.
- No `capture_ns` sidecars: frame index is the only time base.
- In 11-05-57 and 11-18-43, cam4 drifts 1–2 frames late during the take (measured
  from bounce timing). Out of scope to fix here beyond reporting it.
- Already produced per take in `analysis/` (by `processing/tools/`):
  `detections.csv` (YOLO + 2D tracker, every frame, every camera), `moving.csv`
  (static balls / fixed false positives removed), `rallies.csv`, `bounces.csv`
  (crude 2D bounce candidates), `alignment.txt`.
- Coverage: near-half bounces are seen by cams 0, 1, 2; far-half bounces almost only
  by cams 3 and 4. Cam5 (behind the far baseline) sees the ball moving along its
  view axis and rarely registers a bounce.
- Lenses: 135° on cams 0, 4, 5; 90° on cam 3 (others per `camera-positions.md`).
  Wide lenses bend court lines near the image edges.

## Calling rule (decided)

- **IN = inside the singles court, either half.** Serve boxes ignored. The footage
  contains **no serves** (practice hitting; rallies start with a feed or drop-hit),
  so no serve detector is needed. *Builder's call:* flag the first bounce of each
  rally as `rally_start` in the output so it can be excluded from numbers if it
  turns out to be odd.
- Lines are part of the court (contact on the line is IN).
- Court geometry from `docs/camera-positions.md`: singles sidelines at |X| = 4.115 m,
  baselines at |Z| = 11.885 m, measured to the **outer edge** of the lines.
  (The doc's X sign labels are inconsistent; the singles court is symmetric so it
  doesn't matter for calls.)
- Output a signed distance to the nearest singles boundary (negative = inside).

## Approaches considered

- **A. Per-camera 2D, then combine — chosen.** Per-camera homography + one
  radial-distortion term from clicked court points; 2D Kalman bounce detection per
  camera; project each camera's bounce to the court; combine; call. Fastest,
  reuses existing outputs, parts carry over to the 3D route; cross-camera spread is
  a built-in error measure. Limited by 2D bounce timing (at 30fps one frame ≈ 0.5 m
  for a fast ball).
- **B. Light 3D (roadmap).** solvePnP per camera, triangulate, 3D Kalman with
  gravity. Needed eventually, ~2× the work before anything is visible, and depends on
  near/far frame alignment we can't verify yet. Deferred.
- **C. Projection agreement.** Project every camera's ball position onto the ground
  each frame; the bounce is where projections agree. No physics, but needs ≥ 2
  well-timed cameras per bounce (far side has only cams 3/4, cam4 drifts). **Used
  only as a confidence signal on top of A**, not as the detector.

## Design (approach A)

### 1. Court model — shared module

`processing/court.py`: court line segments and named key points in court
coordinates (X, Z on the ground, metres), singles boundary, `is_in(x, z)`, and
`signed_distance_to_singles(x, z)`. Used by calibration, calling, and drawing.

### 2. Calibration — click tool + fit

- `processing/tools/calibrate_court.py <date>/<time>`: local web page (same pattern
  as `label_bounces.py`), one camera at a time on a chosen frame. The user clicks
  known court points (line corners, T's, intersections) and may also click
  **points anywhere along a named line** (constrains distortion where there are few
  intersections). Saves clicks so work can resume.
- Fit per camera: homography image ↔ court plane plus **one radial distortion term**
  (k1, distortion centre at image centre), by minimising reprojection error of
  clicked points (line points: distance to the line). 8–12 good points per camera.
- *Builder's call — wide lenses:* the 135° cameras (0, 4, 5) may need more. If k1
  alone misses the target, add k2 and/or fit the distortion centre, given enough
  points (clicked line points help). Note `camera-positions.md` says 1280×800 but the
  videos are 1280×720 (a sensor crop), so the optical centre need not be the image
  centre. A camera that still misses the target is kept, flagged, and weighted
  down in the combined position — not silently dropped.
- Output `calibration/2026-09-15/cam<N>.json`: H (court→undistorted image), k1,
  image size, clicked points, per-point residuals, RMS. Format must be extendable by
  the later full calibration (K, dist, R, t).
- Validation: overlay projected court lines on the frame; report RMS per camera.
  Target RMS < 5 px at 1280×720 (rough-demo bar; roadmap's 2 px is for Phase 1).
  The JSON stores whichever distortion terms were fitted (k1, optional k2, centre).
- Calibration is done once on 10-58-29 and reused for the other takes (cameras
  were not moved during the session); the overlay is checked per take.
- `processing/calibration.py`: load a camera's calibration; `image_to_court(u, v)`
  and `court_to_image(x, z)` including the distortion term.

### 3. Bounce detection — 2D Kalman per camera

- Input: `moving.csv` within rallies (`rallies.csv`).
- Per camera, a Kalman filter on image position with a constant-acceleration (or
  constant-velocity + gravity-like vertical term) model follows each 2D track; it
  replaces the greedy linking + rule in `find_bounces.py`.
- Bounce candidate: sharp flip of image vertical velocity (down → up) together with
  an innovation spike / model break. Refine timing by fitting the track before and
  after the break (e.g. parabola in image y vs time each side) and intersecting →
  **sub-frame bounce time and image position**.
- Contact point in the image: ball centre at the bounce time (detections only carry
  centres; the ~3 cm ball-radius bias is accepted for the demo).
- Racket hits also flip direction; reject candidates whose projected court position
  falls well outside the court or whose image position is far above the ground
  plane prediction where possible. Remaining hits are reported, not hidden.

### 4. Combine cameras and call

- Group per-camera bounces of the same event (within a few frames; existing
  grouping logic).
- Project each camera's bounce point to the court; combined position = median
  (weighted by calibration quality if useful).
- **Spread** (max distance between camera projections) = disagreement measure.
  **Agreement check (approach C):** in a ±N-frame window, project every seeing
  camera's ball position per frame; record the minimum spread and its frame offset
  from the detected bounce. Both go in the output as confidence signals.
- Single-camera bounces are allowed (far side often has one good view) and flagged.
- Call with `court.is_in`; record signed distance to the singles boundary.

### 5. Outputs (per take, in `recordings/<date>/<time>/analysis/`)

- `calls.csv`: event, rally, frame (sub-frame), cameras, per-camera court x/z,
  combined x/z, spread, agreement min-spread, signed distance, call, flags.
- `court_map.png`: top-down singles/doubles court, every bounce as a dot coloured by
  call, with spread shown (e.g. small ellipse or per-camera points).
- `demo.mp4`: 2×3 grid of the six camera views (downscaled) with projected court
  lines, ball detections, and bounce markers labelled IN/OUT for ~1 s, plus a live
  top-down map panel accumulating bounces.

### 6. Review (optional last step)

Adapt `label_bounces.py` into a review page: show the system's call, court position
and per-camera points; the user confirms or corrects (in/out/not-a-bounce).
Produces a first accuracy number (all bounces and close calls, per roadmap insight
#5). Not required for the demo to count as done.

## Guarding against over-tuning (builder's call)

No labels exist yet. Thresholds (Kalman, bounce, grouping, hit rejection) are set
on **10-58-29 only** and then **frozen**; 11-05-57 and 11-18-43 are run as held-out
takes and reported without retuning. Spread and agreement are reported, never used
as a tuning objective, so they stay honest error measures. If the review step (§6)
is done, its labels come from held-out takes first.

## Code organisation (builder may adjust)

- Shared modules: `processing/court.py`, `processing/calibration.py`,
  `processing/bounce_2d.py`, `processing/line_judge.py`.
- Command-line tools in `processing/tools/`: `calibrate_court.py`,
  `call_lines.py` (bounces → calls.csv + court_map.png), `render_demo.py`.
- Calibration JSON committed under `calibration/`; `recordings/` stays gitignored.
- Python env: `~/.pyenv/versions/tennis-analysis-env` (ultralytics + ROCm torch).
- Unit tests next to existing ones (`processing/test_*.py`): court geometry and
  in/out edge cases, homography+k1 fit recovering a known synthetic camera.

## Done when

- All six cameras of 10-58-29 calibrated with overlay checked and RMS reported.
- `calls.csv`, `court_map.png`, `demo.mp4` produced for 10-58-29 by scripts, from
  `moving.csv`/`rallies.csv`, with no hand labels in the loop.
- Per-bounce spread and agreement are reported, with a short summary (median
  spread near/far side, share of single-camera bounces).
- Same scripts, with thresholds frozen, run on 11-05-57 and 11-18-43 and reported
  as held-out.
- Any camera above the RMS target is listed with its RMS and the weight it got.

## Left to the builder

Kalman model details and thresholds, grouping window, distortion-fit optimiser,
demo video layout details, click-tool UI details, how racket hits are filtered
beyond the rules above.
