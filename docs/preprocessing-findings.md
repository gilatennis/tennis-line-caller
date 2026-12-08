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

Next step (per-camera confidence + unsharp mask in `ball_detector.py`): `docs/roadmap.md`, Phase 5.
