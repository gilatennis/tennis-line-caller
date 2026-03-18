# Ball Detection Model Retraining Plan

## Motivation

The current model (`best.pt`) was trained on images from a standard phone camera where fast-moving tennis balls appear as motion blurs. The new camera setup uses **global shutter high-speed cameras** that capture the ball as a sharp, round object in every frame. This domain shift is the primary reason to retrain from scratch rather than fine-tune the existing model.

**Current model performance:**
- mAP@50: 75.1%
- mAP@50-95: 37.8%
- Very few detections above 0.8 confidence
- Low recall — many frames with ball undetected

**Expected improvement from new dataset:**
- Cleaner, more consistent ball appearance (sharp, round)
- Higher confidence detections
- Better recall due to visual consistency across frames

---

## Starting Point

- **Base model:** `yolo11s.pt` (ImageNet pretrained — fresh start, not `best.pt`)
- **Source footage:** `recordings/2026-02-23/` — 2 sessions, 3 cameras each (6 MP4 files)
  - `camera_0_BASELINE_NEAR.mp4` (×2 sessions)
  - `camera_1_NET_NEAR_LEFT.mp4` (×2 sessions)
  - `camera_2_NET_NEAR_RIGHT.mp4` (×2 sessions)

---

## Step 1 — Frame Extraction

**Script:** `models/ball_detection/scripts/extract_frames.py`

Extract a sampled subset of frames from each recording to avoid near-duplicate frames and keep the dataset manageable.

**Behavior:**
- Iterate over all MP4s in `recordings/2026-02-23/` (both sessions)
- Sample every Nth frame (configurable, default: every 20th frame)
- Save frames as JPEG to `models/ball_detection/datasets/raw_frames/<camera_position>/`
- Deduplicate across sessions (same camera position, same frame content) using filename + session prefix
- Print summary: frames extracted per camera, total frame count

**Output structure:**
```
datasets/raw_frames/
  BASELINE_NEAR/
    12-59-45_frame_0000.jpg
    12-59-45_frame_0020.jpg
    ...
    13-06-41_frame_0000.jpg
    ...
  NET_NEAR_LEFT/
    ...
  NET_NEAR_RIGHT/
    ...
```

**Sampling rationale:**
- Videos are 90fps; every 20th frame = one frame every ~0.22 seconds
- 6 videos × ~200 frames = ~1200 total frames, matching the labeling target
- Provides good temporal spacing without too many near-duplicates

---

## Step 2 — Manual Labeling

**Tool:** Label Studio running at `http://localhost:8080`

### 2a — Upload frames via API

Rather than uploading 1200 images one by one, serve the frames with a local HTTP file server and import a JSON task list pointing to them.

**Script:** `models/ball_detection/scripts/upload_to_labelstudio.py`

**Process:**
1. Start a local file server pointing at `datasets/raw_frames/`:
   ```bash
   python -m http.server 9000 --directory models/ball_detection/datasets/raw_frames/
   ```
2. Run the upload script — it will:
   - Create a Label Studio project via `POST /api/projects/` with the bounding box label config
   - Build a JSON task list of all frame URLs (`http://localhost:9000/<camera>/<frame>.jpg`)
   - Import all tasks in one request via `POST /api/projects/{id}/import`

**Authentication:** API token from Label Studio user account page, passed as `Authorization: Token <token>`.

**Key API endpoints used:**
| Endpoint | Purpose |
|----------|---------|
| `POST /api/projects/` | Create project |
| `POST /api/projects/{id}/import` | Import all tasks (up to 250K / 200MB per request) |

### 2b — Label in Label Studio UI

1. Open Label Studio in browser (`http://localhost:8080`)
2. Start with `BASELINE_NEAR` — clearest ball view
3. Draw bounding boxes around tennis balls — class: `tennis-ball`
4. Repeat for `NET_NEAR_LEFT` and `NET_NEAR_RIGHT`

**Labeling guidelines:**
- Draw tight bounding boxes around the full ball
- Label partially occluded balls only if clearly identifiable
- Skip ambiguous frames rather than guessing
- For frames with no ball: submit with no annotations (these become background images)

### 2c — Export annotations

Export completed annotations from Label Studio in **YOLO format** via:
```bash
GET /api/projects/{id}/export?exportType=YOLO
```

This produces a zip with `labels/` (YOLO `.txt` files) and `images/` ready for dataset preparation.

**Target volume:**
- Minimum: ~500 labeled frames with ball present
- Background (no-ball) frames: ~100-120 (~10% of dataset)
- More is better — label as much as time allows

---

## Step 3 — Dataset Preparation

**Script:** `models/ball_detection/scripts/prepare_dataset.py`

Takes the labeled raw frames and organizes them into the standard YOLO train/val split.

**Behavior:**
- Read all labeled frames from `datasets/raw_frames/`
- Shuffle and split 80% train / 20% val
- Copy images and labels into the YOLO dataset structure
- Generate `data.yaml`

**Output structure:**
```
datasets/ball_detection_v2/
  images/
    train/
    val/
  labels/
    train/
    val/
  data.yaml
```

**`data.yaml` content:**
```yaml
path: datasets/ball_detection_v2
train: images/train
val: images/val

nc: 1
names:
  - tennis-ball
```

---

## Step 4 — Training

**Script:** `models/ball_detection/train.sh`

Adapted from `~/projects/tennis-analytics/train_yolo_tennis_ball.sh`.

**Key parameters:**
```bash
yolo detect train \
  model=yolo11s.pt \
  data=models/ball_detection/datasets/ball_detection_v2/data.yaml \
  epochs=300 \
  patience=50 \
  imgsz=1280 \
  lr0=0.003 \
  batch=-1 \
  device=0 \
  workers=8 \
  project=models/ball_detection/runs \
  name=ball_detection_v2_yolo11s
```

**Differences from original script:**
- `model=yolo11s.pt` — fresh pretrained base, not existing `best.pt`
- `epochs=300` — increased from 200 (per dev-log Phase 2 recommendation)
- `patience=50` — early stopping to avoid overfitting
- Output goes to `models/ball_detection/runs/` (within this repo, not tennis-analytics)

**Runtime:** Expect several hours on GPU depending on dataset size.

---

## Step 5 — Evaluation

After training, evaluate against the val set and compare to current model:

```bash
yolo detect val \
  model=models/ball_detection/runs/ball_detection_v2_yolo11s/weights/best.pt \
  data=models/ball_detection/datasets/ball_detection_v2/data.yaml \
  imgsz=1280
```

**Success criteria:**
- mAP@50 > 85% (up from 75.1%)
- At least 60% of true detections above 0.8 confidence (dev-log Phase 1 target)
- Low false positive rate on background frames

Also run `processing/scripts/test_ball_detection.py` against a recorded video to do a visual sanity check.

---

## Step 6 — Integration

Once the new model meets the success criteria:

1. Replace `models/ball_detection/weights/best.pt` with the new weights
2. Update `models/ball_detection/config.yaml`:
   - `name: ball_detection_v2_yolo11s`
   - `version: "2.0.0"`
   - `source:` point to new runs directory
   - Update `metrics` block with new mAP values
   - `training.epochs: 300`

---

## Future Improvements (Post-Retraining)

From the dev-log improvement plan — not in scope for this retraining but worth doing after:

- **Copy-paste augmentation** — paste extra ball crops onto images to address class imbalance
- **Hard negative mining** — collect false positives from val, add as background, retrain iteratively
- **SAHI inference** — slice frames for better small object detection
- **Temporal smoothing** — Kalman filter for ball tracking across frames

---

## File Checklist

| File | Status |
|------|--------|
| `models/ball_detection/scripts/extract_frames.py` | To create |
| `models/ball_detection/scripts/upload_to_labelstudio.py` | To create |
| `models/ball_detection/scripts/prepare_dataset.py` | To create |
| `models/ball_detection/datasets/ball_detection_v2/data.yaml` | Generated by prepare_dataset.py |
| `models/ball_detection/train.sh` | To create |
| `models/ball_detection/config.yaml` | Update after training |
| `models/ball_detection/weights/best.pt` | Replace after training |
