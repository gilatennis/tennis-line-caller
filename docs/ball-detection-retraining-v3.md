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

Planned. Implementation pending async + pre-filter refactor.
Can use pre-filter for auto-annotation once built.
