# CPU Ball-Candidate Pre-Filter — Integration Plan

> **Note (2026-12-08):** numbers below assume 90 fps. The system now streams **60 fps**
> (tick 16.7 ms; 6 cams × 60 fps = 360 detector runs/s, 7.2× over the measured ~50/s).
> See `docs/roadmap.md` ("Frame rate"). Deferred to Phase 6.

> **REQUIRED** for line-calling. Complements `docs/async-detector-refactor.md`.
> Async alone gives ~8.3 Hz/cam round-robin (~120ms camera handoff lag).
> Async + pre-filter gives ~50 Hz on ball-cam (~12ms handoff). 120ms at
> 12 m/s = 1.5m of ball travel — would miss line calls. Build order:
> async refactor first, then this pre-filter.

## Goal

Reduce YOLO inference load by pre-filtering frames on CPU before GPU.
Only frames with ball-like motion candidate(s) trigger YOLO validation.

**YOLO validates events; it does not search blindly.**

## Target Metrics

| Metric | Current (Level A) | Target (Level B) |
|--------|-------------------|------------------|
| Inference rate per camera | ~15 fps (round-robin) | ~3-5 fps (candidate-triggered) |
| CPU time per frame | 0 | <1 ms |
| False positives passed to YOLO | N/A | <5% of frames |
| Missed ball events | N/A | ~0% (candidate is cheap, tune for recall) |

## Pipeline Position

```
tick():
  [1] frames = receiver.get_all_frame_objs()   (N cameras)
  [2] pre_filter(frames)                   → candidate_cams, candidate_blobs
  [3] pick_best_camera(candidate_cams)     → yolo_cam (or None)
  [4] run tracker on ALL cameras:
        cam == yolo_cam  → detect(frame) + tracker.update()
        cam != yolo_cam  → tracker.predict()
```

Pre-filter runs on all N cameras every tick (~3.6ms for 6 cameras, 0.6ms each).
YOLO runs at most once per tick, on the camera most likely to have the ball.

## Approach: Two-Frame Differencing + Blob Filtering

### Step 1 — Grayscale + Frame Difference

```
curr_gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
diff = cv2.absdiff(curr_gray, prev_gray[cam_id])
```

At 90 fps, ball moves ~5-15 pixels between frames (speed 15-45 m/s at 720px/12m court). Motion signal is strong against static background.

### Step 2 — Adaptive Threshold

```
_, thresh = cv2.threshold(diff, 25, 255, cv2.THRESH_BINARY)
```

Or optionally:

```
thresh = cv2.adaptiveThreshold(diff, 255, ADAPTIVE_THRESH_GAUSSIAN_C, THRESH_BINARY, 31, 5)
```

Simple binary threshold preferred — faster, and court floor has consistent brightness under manual exposure.

### Step 3 — Morphological Cleanup

```
kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
thresh = cv2.morphologyEx(thresh, cv2.MORPH_OPEN, kernel)
```

Removes single-pixel noise. Keeps connected blobs.

### Step 4 — Blob Extraction

```
contours, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
```

Or use `cv2.connectedComponentsWithStats` for richer per-blob stats.

### Step 5 — Candidate Filtering

Each blob checked against ball-sized criteria:

| Filter | Criterion | Rationale |
|--------|-----------|-----------|
| Area | 1-50 px² | Ball at 720p is 3-20 px². Players are 500+ px² |
| Aspect ratio | 0.5-2.0 | Ball is roughly circular. Non-circular blobs = noise |
| Solidity | >0.5 | (contour area / convex hull area). Helps reject noise streaks |
| Position (optional) | Within court ROI | Skip crowd, sky, net edges |
| Velocity (optional) | >2 px/frame | Static blobs = false positives (court markings, etc.) |

Any blob passing all filters → candidate found → this camera is a YOLO candidate.
Per camera: returns `(has_candidates: bool, candidate_count: int, blob_list: list)`.

## Candidate-Driven YOLO Scheduling (replaces round-robin)

Instead of `infer_cam = cam_ids[tick_num % len(cam_ids)]`, YOLO allocation follows:

```
1. Run pre-filter on all cameras → candidate_cams dict
2. Build priority list:
   a. candidate cameras with active (confirmed/coasting) tracks → highest priority
   b. candidate cameras with tentative tracks
   c. candidate cameras with no track yet (potential ball arrival)
   d. non-candidate cameras (lowest — YOLO may still re-acquire a lost track)
3. Pick highest-priority camera for YOLO this tick
4. If no camera has any candidates AND no active tracks coasting → skip YOLO entirely
```

Priority tiebreaker within each tier: camera with most blob candidates.

### Tracker path integration

```
process(frames, tick_num):
  result = {}
  pre_filter.run_all(frames)                → candidate_info per cam_id
  yolo_cam = pick_yolo_camera(candidate_info, self._tracks)

  for cam_id in sorted(frames.keys()):
    frame = frames.get(cam_id)
    if frame is None:
      result[cam_id] = []
      continue

    if cam_id == yolo_cam:
      raw = self.detect(frame)
      for d in raw: d.camera_id = cam_id
      result[cam_id] = self._tracker.update(cam_id, raw, dt=1.0)
    else:
      result[cam_id] = self._tracker.predict(cam_id, dt=1.0)

  return result
```

If `yolo_cam is None` (no candidates, no coasting tracks), `predict()` runs on all cameras. No YOLO this tick.

### No-tracker path integration

For `--detect` without `--track`:

```
process(frames, tick_num):
  result = {}
  pre_filter.run_all(frames) → candidate_info
  yolo_cam = pick_yolo_camera(candidate_info, ...)

  if yolo_cam is None:
    return result                          # skip YOLO entirely this tick

  frame = frames.get(yolo_cam)
  if frame is not None:
    raw = self.detect(frame)
    for d in raw: d.camera_id = yolo_cam
    result[yolo_cam] = raw
  return result
```

## Camera Handoff Logic (critical for 6 cameras)

When ball crosses court:
1. Camera 0's pre-filter detects no motion → YOLO stops allocating to cam 0
2. Camera 0's tracker `predict()` keeps coasting (but max_coast=10 means 10 ticks ~110ms before deletion)
3. Camera 3's pre-filter detects motion blobs → cam 3 enters candidate list
4. Camera 3 gets YOLO allocation within 1-2 ticks → detection → tracker creates tentative track
5. After 3 YOLO confirmations → track confirmed (green) on cam 3
6. Camera 0's track deletes after 10 coasting ticks

Worst-case handoff latency: 1 tick (11ms) for pre-filter to notice blob + 3 ticks for track confirmation = ~44ms. Acceptable.

## Module Design

### New File: `linecaller/detect/ball_prefilter.py`

```python
class BallPreFilter:
    def __init__(
        self,
        num_cameras: int,
        min_area: int = 1,
        max_area: int = 50,
        diff_threshold: int = 25,
        min_velocity: float = 0.0,  # 0 = disable velocity check
    )
    def run_all(
        self, frames: dict[int, np.ndarray]
    ) -> dict[int, CandidateInfo]

@dataclass
class CandidateInfo:
    has_candidates: bool
    candidate_count: int
    # optional: centroids for velocity check
```

### Per-Camera State

```
self._prev_gray: dict[cam_id, np.ndarray]   # previous frame (grayscale)
self._prev_centroids: dict[cam_id, list]     # previous blob centroids (for velocity)
```

### Integration Points

**`linecaller/detect/ball_detector.py`**: Accept optional `BallPreFilter` instance in constructor. In `process()`, replace round-robin `infer_cam = cam_ids[tick_num % len(cam_ids)]` with `yolo_cam = pick_yolo_camera(candidate_info)`.

**`linecaller/live/main.py`**: `--prefilter` CLI flag. Init `BallPreFilter(num_cameras=6)`. Pass to `BallDetector`.

**`linecaller/live/stream_pipeline.py`**: No changes. Pre-filter is transparent to pipeline — process() API unchanged.

**`linecaller/detect/ball_tracker.py`**: No changes needed. Tracker already handles missed detections (predict → coast → delete at max_coast=10).

**`linecaller/detect/detection_types.py`**: No changes needed.

## Fallback / Safety

Pre-filter is intentionally biased for **recall > precision**. It should pass more candidates to YOLO rather than miss balls. YOLO is the final authority on whether a detection is real.

- Default `min_area = 1` (catch everything)
- Default `diff_threshold = 20` (low threshold = many candidates)
- Tune downward after deployment if YOLO load is too high

If pre-filter accidentally filters too aggressively (missed balls in testing), add a `--no-prefilter` flag to fall back to Level A behavior (YOLO on every staggered frame).

## Court Region-of-Interest (Optional, Phase 2 of Level B)

Define rectangular ROIs per camera based on known court positions (from `docs/camera-positions.md`). Only accept blobs within the court area. Reject sky, spectator stands, net posts, etc.

ROI config per camera can be stored in `system_config.json` or a separate `court_roi.json`.

Implementation deferred until court geometry is finalized.

## Velocity Check (Optional, Phase 2 of Level B)

Track blob centroids between consecutive frames. Compute displacement. Ball at 90fps moves 5-15 px consistently. Stationary blobs (court markings, net texture) get zero displacement → rejected.

Requires:
- `_prev_centroids[cam_id]` storage
- Simple nearest-neighbor matching between current and previous blob centroids
- Threshold: min displacement > 2 px

## Kalman Filter Tracking

Done — see `linecaller/detect/ball_tracker.py` (the plan doc was removed in 6c39a95).

Pre-filter and Kalman tracker are complementary: pre-filter gates YOLO, tracker smooths detections and fills gaps between ticks.

## Latency Budget

| Step | Time (CPU) |
|------|------------|
| BGR→Gray | ~0.1 ms |
| absdiff | ~0.05 ms |
| threshold | ~0.02 ms |
| morphology open (3×3) | ~0.1 ms |
| findContours | ~0.3 ms |
| Filter loop (5-20 blobs) | ~0.01 ms |
| **Total per camera** | **~0.6 ms** |
| **Total for 6 cameras** | **~3.6 ms** |
| **Tick budget (90fps)** | **11.1 ms** |

Pre-filter overhead (~3.6ms) + 1 YOLO inference (~14ms at 960px) = ~18ms, under worst-case budget of 11.1ms + GPU async overlap. YOLO runs asynchronously on GPU while CPU processes next frame's pre-filter.

## Verification

Test plan (after implementation):
1. Run Level A (YOLO-only) on a recorded session, log all YOLO detections
2. Run Level B (pre-filter + YOLO) on same session
3. Compare: detection count, missed events, false positive suppression
4. Tune diff_threshold, min_area, max_area based on results

## Files to Create/Modify

| File | Action | Notes |
|------|--------|-------|
| `linecaller/detect/ball_prefilter.py` | New | `BallPreFilter` class, `CandidateInfo` dataclass |
| `linecaller/detect/ball_detector.py` | Modify | Accept optional `BallPreFilter`. Replace round-robin with `pick_yolo_camera()`. Handle both tracker and no-tracker paths. |
| `linecaller/live/main.py` | Modify | `--prefilter` CLI flag. Init `BallPreFilter(num_cameras=6)`. Pass to `BallDetector`. |
| `linecaller/detect/ball_tracker.py` | No change | Already handles missed detections gracefully |
| `linecaller/live/stream_pipeline.py` | No change | Pre-filter is transparent — process() API unchanged |
| `linecaller/detect/detection_types.py` | No change | No new fields needed |

## Implementation Order

1. BallPreFilter module + unit test on sample frames
2. Wire into BallDetector with `--prefilter` flag, candidate-driven scheduling
3. Test with tracker path (default with `--track`)
4. Test with no-tracker path (`--detect` without `--track`)
5. Benchmark on recorded sessions, tune thresholds
6. (Later) Add court ROI from camera-positions
7. (Later) Add velocity check

## Estimate

~4-7 hours for core implementation + tracker integration + basic tuning.
