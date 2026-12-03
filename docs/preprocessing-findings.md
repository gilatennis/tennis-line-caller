# Preprocessing Findings

Test tool: `processing/scripts/test_preprocessing.py`. Tested on session
`2026-05-19/14-57-54` camera 0 (BASELINE_NEAR, 135° FOV, OV9281 mono sensor).

Goal: improve ball detection recall on wide-FOV cameras where the ball is only ~2 pixels.

## Results

| Variant | Effect | Verdict |
|---|---|---|
| **none** (raw) | Baseline | — |
| **clahe** | Zero detections. CLAHE creates patterns the model was never trained on. | Dead end |
| **unsharp** | +2 true-positive frames vs raw at same conf. No false positives added. ~0.02 confidence boost. | Ship |
| **clahe+unsharp** | Most detections overall, but also most false positives. | Reject |

## Mechanism

Unsharp mask boosts edge contrast (ball vs court Δ goes from ~2 to ~20), so the
model's conv filters activate more strongly on the same 2-pixel blob. It does NOT
overcome the resolution limit — it extracts a stronger signal from the same pixels.

## Planned Implementation (TODO)

- [ ] Per-camera confidence threshold in `ball_detector.py`:
  - Cameras 0, 5 (wide-FOV BASELINE): `conf=0.25`
  - Other cameras: `conf=0.45` (default)
  - Tracker's `confirmation_frames=3` and `min_track_conf=0.3` suppress false positives from lower conf
- [ ] Unsharp mask preprocessing in `ball_detector.py`:
  - `--preprocess unsharp` CLI flag in `main.py`
  - `cv2.GaussianBlur` + `cv2.addWeighted` before YOLO inference
  - Configurable sigma (default 3.0) and strength (default 1.5)
- [ ] Evaluate on 500+ frames across multiple sessions before considering model retraining
