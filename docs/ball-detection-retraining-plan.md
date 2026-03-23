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

Ultralytics recommends 1,500+ labeled images per class for good performance (minimum viable: ~300). For a simple, consistent single-class object like a tennis ball, fewer images can work — but three complicating factors push the target higher:

- **Three camera angles** — the ball looks different from each (size, position, trajectory)
- **Varying distance** — ball appears 10–30px across cameras, very different scales
- **Motion blur** — fast-moving ball may be slightly elongated even on global shutter

| Tier | Ball-present frames | Notes |
|------|-------------------|-------|
| Minimum | ~300 total | Likely underfit across 3 cameras |
| Good | ~1,500 total (~500 per camera) | Recommended target |
| Better | 3,000+ | If recall is still low after first training |

- **Background (no-ball) frames:** ~10% of dataset (~150–200) to reduce false positives
- Not every frame has the ball visible — expect 30–60% ball presence depending on the drill
- 1,500 ball-present frames is very achievable from the 12,021 available frames
- More is always better — label as much as time allows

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

## Image Preprocessing Research

Context: monochrome global-shutter camera, 90fps, indoor court, ball ~10–30px diameter depending on camera distance.

### Should YOLO train and infer on raw or preprocessed images?

**Train and infer on raw images.** Here's why:

| Approach | Verdict |
|----------|---------|
| Raw train + raw inference | **Recommended baseline** |
| CLAHE-only train + CLAHE inference | Worth testing — normalises lighting without destroying context |
| Top-hat train + top-hat inference | Likely worse — destroys context YOLO relies on |
| Raw train + top-hat inference | Worst — domain mismatch kills accuracy |

YOLO relies on surrounding context (court geometry, relative position, size relative to surroundings) to make confident predictions. Top-hat turns most of the image black, destroying that context. YOLO's backbone was pretrained on ImageNet natural images — raw frames are much closer to that distribution.

**Top-hat is better suited as a pre-filter** to generate candidate regions (see future improvements), not as the primary YOLO input.

CLAHE alone (without top-hat) is safer if lighting varies across sessions — it normalises contrast without destroying spatial context. Worth A/B testing against raw.

### Where preprocessing runs

The Pi is already busy encoding H264 at 90fps. Python-based preprocessing on the Pi would compete for CPU and likely drop frames. All preprocessing and inference runs on the **central computer** after receiving and decoding the stream:

```
Pi: capture → H264 encode → RTP stream
Central: RTP receive → H264 decode → [optional preprocess] → YOLO inference → line call
```

### Top-hat pipeline (for auto-annotation and future two-stage detection)

White top-hat (`image - morphological_opening(image, SE)`) suppresses slowly-varying background — court surface, lines, net — while preserving small bright blobs like the ball.

**Pipeline: top-hat → CLAHE → normalize**

```python
se = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (37, 37))  # ~1.5× max ball diameter
tophat = cv2.morphologyEx(frame_gray, cv2.MORPH_TOPHAT, se)
clahe = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8))
tophat = clahe.apply(tophat)
cv2.normalize(tophat, tophat, 0, 255, cv2.NORM_MINMAX)
```

Key notes:
- **SE diameter** should be slightly larger than the largest expected ball (~37px for a 25px ball). Objects smaller than SE are retained; larger objects are suppressed.
- **Normalize is essential** — raw top-hat output is low-amplitude (0–50 range). CLAHE + linear stretch to 0–255 makes the ball clearly white and background near-zero.
- The output image is mostly black by design — that is the intended behaviour, not a bug.

**SE size guide by ball diameter:**

| Ball diameter | Recommended SE diameter |
|---|---|
| 10px (far camera) | 15–20px |
| 20px (mid) | 25–30px |
| 30px (near camera) | 38–45px |

For multi-scale (varying distance): run top-hat at two sizes and take `cv2.max()`.

### Frame differencing (powerful addition at 90fps)

`cv2.absdiff(tophat_t, tophat_t-1)` on consecutive top-hat outputs eliminates static false positives (court lines, net) that survive top-hat alone. At 90fps the ball moves significantly between frames so it remains visible; static background cancels out completely.

Most effective for real-time tracking — not applicable for single-frame labeling.

### YOLO small-object improvement: image tiling

From 2024–2025 sports detection literature ([PMC8124271](https://pmc.ncbi.nlm.nih.gov/articles/PMC8124271/), [Nature Sci Reports 2025](https://www.nature.com/articles/s41598-025-06365-3)): split each frame into 2×2 tiles and run YOLO on each tile at full model input resolution (640×640). This makes the ball appear 2–4× larger relative to input size, significantly improving recall for 10–30px objects.

Implemented by [SAHI](https://github.com/obss/sahi) (Slicing Aided Hyper Inference) — see future improvements.

### Scripts

- `models/ball_detection/scripts/preview_image.py` — view a single image with preprocessing, modes: `clahe`, `sharpen`, `combined`, `tophat`, `tophat_sharpen`. Use `--radius` to tune SE size.
- `models/ball_detection/scripts/preprocess_frames.py` — interactive side-by-side comparison with sliders across multiple images

### References

- [OpenCV Morphological Transformations](https://docs.opencv.org/4.x/d9/d61/tutorial_py_morphological_ops.html)
- [Top-hat transform — Wikipedia](https://en.wikipedia.org/wiki/Top-hat_transform)
- [Enhancement of Speed and Accuracy Trade-Off for Sports Ball Detection — PMC8124271](https://pmc.ncbi.nlm.nih.gov/articles/PMC8124271/)
- [Tennis ball detection based on YOLOv5 with TensorRT — Nature Sci Reports](https://www.nature.com/articles/s41598-025-06365-3)
- [Multi-Shadow Tennis Ball Detection by RTMDet-Light — IET Image Processing](https://ietresearch.onlinelibrary.wiley.com/doi/10.1049/ipr2.70054)
- [Ball Tracking in Sports with Computer Vision — Roboflow](https://blog.roboflow.com/tracking-ball-sports-computer-vision/)
- [Blob Detection Using OpenCV — LearnOpenCV](https://learnopencv.com/blob-detection-using-opencv-python-c/)

---

## Future Improvements (Post-Retraining)

From the dev-log improvement plan — not in scope for this retraining but worth doing after:

- **Copy-paste augmentation** — paste extra ball crops onto images to address class imbalance
- **Hard negative mining** — collect false positives from val, add as background, retrain iteratively
- **SAHI inference** — slice frames 2×2 for better small object detection; each tile fed to YOLO independently
- **Frame differencing** — `absdiff` on consecutive top-hat frames to isolate moving ball from static background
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
