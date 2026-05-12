# Kalman Filter Ball Tracker — Plan

## Goal

Smooth YOLO detections across frames using a Kalman filter per track.
Eliminate bbox flicker, predict through missed/staggered frames, assign stable track IDs.

Establishes temporal continuity — prerequisite for bounce detection (vy sign flip).

## Benefits Over Current Level A

| Issue | Current (Level A) | With Kalman |
|-------|-------------------|-------------|
| Bbox flicker | Box jumps 2-5 px per detection | Smoothed, stable |
| Missed frames (stagger) | Camera silent every 5 of 6 ticks | Predict position, still have bbox |
| Occlusion / brief loss | Detection disappears then reappears | Coast with prediction for N frames |
| False positives | Single-frame noise passes YOLO | Track must survive >1 frame to be confirmed |
| Bounce detection | Not possible without trajectory | vy sign change = bounce candidate |

## Architecture

```
BallDetector.detect(frame) → raw detections
       │
       ▼
BallTracker.update(cam_id, raw_detections, frame_time)
       │
       │  (per camera: KF predict → data association → KF update)
       │
       ▼
ball_detector.process() returns: dict[cam_id, list[TrackedDetection]]
  TrackedDetection has: bbox, confidence, track_id, velocity(vx, vy), status
```

## State Vector (per track)

```
x = [cx, cy, vx, vy]^T   (center point, velocity in pixels/frame)
```

| State | Meaning | Unit |
|-------|---------|------|
| cx | Bbox center x | px |
| cy | Bbox center y | px |
| vx | X velocity | px/frame |
| vy | Y velocity | px/frame |

## Kalman Filter Matrices

### State Transition (constant velocity model)

```
dt = time_since_last_update (frames)

F = [[1, 0, dt, 0],
     [0, 1, 0,  dt],
     [0, 0, 1,  0],
     [0, 0, 0,  1]]
```

### Measurement (observe position only)

```
H = [[1, 0, 0, 0],
     [0, 1, 0, 0]]
```

### Noise

```
Q = process_noise * I₄    (low: ball motion is smooth, 0.01-0.1)
R = measurement_noise * I₂ (moderate: YOLO bbox jitter, 5-25 px²)
```

Defaults: `Q = 0.01`, `R = 10`. Tunable per deployment.

## Implementation

Use `filterpy.kalman.KalmanFilter` (pure Python, no OpenCV contrib dependency).

Or handwritten numpy KF (4×4 matrices, ~30 lines) if dependency avoidance matters.

### New File: `processing/ball_tracker.py`

```python
from dataclasses import dataclass
import numpy as np
from filterpy.kalman import KalmanFilter

@dataclass
class TrackedDetection:
    bbox_xyxy: list[float]
    confidence: float
    track_id: int
    vx: float          # px/frame
    vy: float          # px/frame
    status: str        # "confirmed" | "tentative" | "coasting"
    age: int           # frames since track creation

class BallTracker:
    def __init__(
        self,
        max_coast_frames: int = 10,
        confirmation_frames: int = 2,
        iou_threshold: float = 0.3,
        max_distance: float = 150.0,  # px, for center-distance matching
    )

    def update(
        self,
        camera_id: int,
        detections: list[Detection],
        dt: float = 1.0,
    ) -> list[TrackedDetection]

    @property
    def active_tracks(self) -> dict[int, list]:
        """All confirmed tracks with current predictions."""
```

### Data Association: Hungarian + IoU

1. Predict each existing track's state forward by dt using KF
2. Compute IoU between predicted bboxes and new detections
3. Hungarian algorithm (scipy or handwritten) for optimal assignment
4. Matched pairs: KF update with measurement
5. Unmatched detections: spawn new tentative track
6. Unmatched tracks: increment coast counter; delete if > max_coast

Fallback: if scipy not available, greedy nearest-neighbor by bbox center distance works at low track counts (1-3 balls per camera).

### Track Lifecycle

```
         detection matched
  TENTATIVE ───────────────► CONFIRMED
      │                          │
      │ unconfirmed after N      │ no detection for M frames
      ▼                          ▼
   DELETED                    COASTING
                                  │
                         detection matched
                                  │
                                  ▼
                              CONFIRMED
```

### Bbox From State

KF tracks center point + velocity. Reconstruct bbox from center:

```python
w = bbox[2] - bbox[0]  # from last measurement
h = bbox[3] - bbox[1]
cx, cy = kf.x[0], kf.x[1]
bbox = [cx - w/2, cy - h/2, cx + w/2, cy + h/2]
```

Or track [x1, y1, x2, y2, vx1, vy1, vx2, vy2] (8-state KF) for per-corner smoothing. Simpler: 4-state center + velocity, keep bbox size from last measurement.

## Integration with BallDetector

**Option A — Tracker wraps Detector (recommended)**

```
BallDetector.process():
  raw = self.detect(frame)           # YOLO inference (if this cam's tick)
  tracked = self.tracker.update(cam_id, raw, dt=ticks_since_last_update)
  return {cam_id: tracked}
```

BallDetector owns the tracker. `process()` always returns detections per camera — either fresh YOLO (updated by KF) or pure KF prediction when camera is skipped by round-robin.

This means ALL cameras get detections on every tick, not just the one being inferred. Stagger becomes invisible to downstream consumers.

**Option B — Tracker is independent layer**

```
StreamPipeline.tick():
  frames = receiver.get_all_frames()
  raw = detector.process(frames, tick_count)  # round-robin, 1 camera
  tracked = tracker.update_all(raw, tick_count)  # predict all, update 1
  display.render(frames, detections=tracked)
```

Separate layer in pipeline. Cleaner separation but more wiring.

**Choose Option A** — BallDetector owns the tracker. Simpler API. `process()` always returns per-camera detections with tracking.

## Per-Camera Timing

BallDetector tracks `ticks_since_last_update[cam_id]`. When a camera is not inferenced this tick:
- KF predicts forward by dt (1 frame)
- Return predicted bbox with status="coasting" if within max_coast, else None

When a camera IS inferenced this tick:
- KF predicts forward by dt
- Data association with fresh YOLO detections
- KF update for matched tracks
- Return updated bbox with status="confirmed"

Result: display always shows a bbox per camera, no flicker, stable track IDs.

## Bounce Detection Hook (Future)

A bounce is a sign change in vertical velocity:

```
vy frame N-1 > 0  (ball moving down)
vy frame N   < 0  (ball moving up after bounce)
```

Kalman-estimated vy is noise-filtered — more reliable than raw frame-to-frame displacement. When `BallTracker` detects vy sign flip + ball near court line → emit `BounceEvent`.

Bounce event data: camera_id, timestamp, position (cx, cy), approach velocity, rebound velocity.

Deferred to separate bounce-detection module.

## Files

| File | Action |
|------|--------|
| `processing/ball_tracker.py` | New. `BallTracker`, `TrackedDetection` dataclass, `Track` class |
| `processing/ball_detector.py` | Accept optional `BallTracker`. In `process()`, always return per-camera tracked detections (predict for skipped cameras). `last_tracked` cache per camera. |
| `processing/detection_types.py` | Add `TrackedDetection` dataclass (or put in ball_tracker.py) |
| `processing/main.py` | `--track` CLI flag. Init BallTracker. Pass to BallDetector. |

No changes needed to `stream_pipeline.py`, `display_manager.py`, or `command_handler.py` — the BallDetector.process() return type is backward-compatible (just richer data).

## Dependencies

- `filterpy` (pure Python, `pip install filterpy`) — OR handwritten numpy KF
- No OpenCV contrib needed
- No scipy (greedy matching works for 1-3 tracks per camera)

## Verification

1. Run on recorded session with `--detect --track`
2. Verify: every camera has bbox every frame (no gaps from stagger)
3. Verify: bbox is smooth (no >5px jumps between frames)
4. Verify: track IDs stable (same ball gets same ID across frames)
5. Verify: ball through occlusion/passer — track coasts then re-acquires
6. Print per-track state: position, velocity, status

## Implementation Order

1. Write Kalman filter + data association (ball_tracker.py)
2. Integrate into BallDetector.process() (Always-return path)
3. Test on recorded session
4. Tune Q, R, max_coast
5. Add prediction visualization (dashed bbox for coasting tracks)
6. (Later) Bounce detection hook
7. (Later) Multi-camera track fusion

## Estimate

~3-4 hours for core implementation + basic tuning.
