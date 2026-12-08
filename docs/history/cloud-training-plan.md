# Ultralytics Cloud Training Setup Plan

> Historical (frozen 2026-12-08). Training was done; the resulting model is described in `models/ball_detection/README.md`.

Goal: Train tennis ball detector on Ultralytics Cloud Platform instead of local 12GB GPU (would take ~7 days locally).

## Step 1 — Account Setup

1. Sign up at <https://platform.ultralytics.com>
2. **Use a company/work email** → $25 free signup credit (vs $5 with gmail/outlook)
3. No credit card required to start

## Step 2 — Prepare Dataset for Upload

Current dataset: `models/ball_detection/datasets/tennis_ball_v2/` (2229 images, 80/10/10 split, YOLO format)

Zip for upload:

```bash
cd models/ball_detection/datasets
zip -r tennis_ball_v2.zip tennis_ball_v2/
```

Free plan limits: **10 GB upload, 100 GB storage**. Dataset should be well under these.

## Step 3 — Upload Dataset

- Platform → Datasets → Upload
- Format: ZIP containing `images/`, `labels/`, and `tennis_ball.yaml`
- Note: Ultralytics may auto-reference via `ul://username/datasets/tennis_ball_v2` URI

## Step 4 — Create Project + Model

- Create new Project ("Tennis Line Caller")
- Start Training dialog:
  - **Dataset**: tennis_ball_v2 (from Your Datasets)
  - **Model base**: YOLO26s or YOLO12s (platform currently features YOLO26 — newer series; check if YOLO12s still listed. YOLO26s likely better small-object recall)
  - **Epochs**: 150
  - **Batch Size**: 16 (will auto-adjust for selected GPU)
  - **imgsz**: 1280 (critical for small objects)

## Step 5 — Advanced Settings (YAML Editor)

Click **Advanced Settings** → paste this YAML (40+ params supported, validated automatically):

```yaml
# Optimization
optimizer: AdamW
lr0: 0.001
lrf: 0.01
momentum: 0.937
weight_decay: 0.0005
warmup_epochs: 3
cos_lr: true
amp: true
patience: 30

# Augmentation — tuned for grayscale monochrome input
hsv_h: 0.0
hsv_s: 0.0
hsv_v: 0.4
degrees: 5.0
translate: 0.1
scale: 0.5
fliplr: 0.5
flipud: 0.0
mosaic: 0.5
close_mosaic: 15
mixup: 0.1
copy_paste: 0.3

# Loss weights — favor box regression for tiny objects
box: 7.5
cls: 0.5
dfl: 1.5
```

Tip: the YAML editor also supports **Copy from existing model** — if you train once locally and want to replicate, copy the JSON from the local run.

## Step 6 — GPU Selection & Cost Estimate

Recommended GPUs (from Billing docs):

| GPU | VRAM | $/hr | Use case |
|-----|------|------|----------|
| **RTX A5000** | 24 GB | $0.27 | Cheapest 24GB option |
| **RTX 4090** | 24 GB | $0.59 | Best price/performance |
| **RTX 3090** | 24 GB | $0.46 | Middle ground |

Platform computes real-time cost estimate before you click Start.

### Cost Estimation Factors (per docs)

- `imgsz=1280` = **4.0x** compute vs 640 baseline
- `batch=16` baseline, larger batches = more efficient
- Startup overhead: ~5 min per run

### Expected Cost for this Workload

- ~2229 images × 150 epochs @ imgsz=1280
- RTX A5000: ~30-40 hrs × $0.27 = **~$8-11**
- RTX 4090: ~15-20 hrs × $0.59 = **~$9-12**
- **Free $25 credit covers the whole run** on work-email signup

## Step 7 — Smoke Test First

Before committing to 150 epochs:

1. Run a **50-epoch test** on the cheapest GPU (~$3-4)
2. Check mAP50 curve — if plateau looks promising, run full 150 epochs
3. Platform charges actual GPU time, so cancelling early = cheaper

## Step 8 — Monitor & Download

- Real-time charts: mAP, loss, GPU util, memory, temp
- On completion: best.pt uploaded to platform
- Download best.pt → save to `models/ball_detection/weights/`

## Known Caveats

1. **YOLOv12s availability**: platform docs reference YOLO26 as latest. Verify YOLO12s still in model picker; if not, use YOLO26s (newer, likely comparable or better).
2. **Failed runs are NOT charged** (config errors, OOM). Safe to experiment.
3. **Dataset splits**: platform may re-split if it doesn't detect your 80/10/10 — verify the uploaded `tennis_ball.yaml` points to existing `images/train`, `images/val`, `images/test` dirs.
4. **Grayscale note**: platform likely feeds as 3-channel RGB (as our TRAINING_BEST_PRACTICES.md recommends). No `ch=1` config exposed via web UI.

## Next Actions

1. Zip dataset: `cd models/ball_detection/datasets && zip -r tennis_ball_v2.zip tennis_ball_v2/`
2. Sign up with work email
3. Upload dataset → create project → start 50-epoch smoke test on RTX A5000
4. Review results → decide on full run
