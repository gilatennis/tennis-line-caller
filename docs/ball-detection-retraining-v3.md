# Ball Detection v3 Retraining Plan

## Motivation

Current model: tennis_ball_v2_yolo26s — mAP50=0.938, mAP50-95=0.626,
P=0.915, R=0.832. Three gaps to close:
- **Recall 0.832** = 16.8% of balls missed
- **Farside court views**: 0% of current dataset (only nearside)
- **Lighting variety**: 1 condition (indoor, outside light)
- **Background ratio**: 30% (target 10%)

Current model details: `models/ball_detection/README.md`.

## Dataset improvements

- Capture farside court frames (currently 0% of dataset)
- Reduce background ratio: drop ~400 bg-only train frames (30% → 10%)
- Capture varied lighting: shadows, indoor fluorescent, overcast
- Add motion-blurred/bounce-phase frames
- Target: 3,000-4,000 labeled imgs, balanced near+farside

## Training changes (low cost)

- Add P2 detection head (stride 4) for <8px balls
- Bump box=10 (from 7.5) for tighter boxes
- Lower mosaic=0.3 (from 0.5) for less small-object shrinkage
- imgsz=1280, batch=16, AdamW lr0=0.001, 150 epochs patience=30
- Smoke test 50 epochs first

## Success criteria

- R ≥ 0.90, P ≥ 0.90, mAP50-95 ≥ 0.70 on test set
- Real-world: zero missed line calls on 2 unseen videos

## Cost

~$3-5 smoke test, ~$10 full run on Ultralytics Cloud (RTX A5000)

## Status

Planned (roadmap Phase 5). Scope is driven by eval failures: label 3–4k frames
from the pool below, chosen where the line-calling pipeline fails. The CPU
pre-filter could auto-annotate once built.

## Appendix: the v3 frame pool (extracted)

| Camera | Recommended (2,000/cam) | v2 (have) | New from ranges | **Total possible** | vs target | Status |
|---|---|---|---|---|---|---|
| BASELINE_NEAR | 2,000 | 726 | 3,744 | **4,470** | +2,470 (223%) | over |
| NET_NEAR_LEFT | 2,000 | 737 | 5,662 | **6,399** | +4,399 (320%) | over |
| NET_NEAR_RIGHT | 2,000 | 766 | 3,679 | **4,445** | +2,445 (222%) | over |
| NET_FAR_LEFT | 2,000 | 0 | 4,479 | **4,479** | +2,479 (224%) | over |
| NET_FAR_RIGHT | 2,000 | 0 | 5,330 | **5,330** | +3,330 (267%) | over |
| BASELINE_FAR | 2,000 | 0 | 4,484 | **4,484** | +2,484 (224%) | over |
| **Positive total** | **12,000** | **2,229** | **27,378** | **29,607** | +17,607 (247%) | over |

**Verdict:** Surplus of +17,607 imgs (247% of recommendation). Smart sampling recommended.
Per-camera totals are balanced within 1.4×. With 10% background images (~2,960) the full
pool would be ~32,570 images.

Source:
- All new imgs from `recordings/2026-05-19/14-57-54/`
- 6 cameras, 1 session (14-57-54)
- Videos at 90fps, 1280x720 monochrome
- Frame ranges are 0-indexed

Extracted. 27,378 new imgs + 2,229 v2 imgs = 29,607 total in `models/ball_detection/datasets/raw_frames_yolo_v3/`.

**Extraction tools:**
- Config: `models/ball_detection/scripts/frame_ranges.json`
- Script: `models/ball_detection/scripts/extract_frame_ranges.py`
- Time: 102.5s for 27,378 imgs (6 cameras, 45 ranges)
- No YOLO inference, pure OpenCV frame seek

**Filename convention:** `{session}_frame_{NNNN:04d}.jpg`

The per-camera frame ranges (45 ranges) are in `models/ball_detection/scripts/frame_ranges.json`.

