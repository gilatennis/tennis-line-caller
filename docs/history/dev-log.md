# Development Log (frozen 2026-08-07)

> Frozen historical record. The YOLO v1 model referenced here
> (`tennis_ball_nearside_yolov11s`) has been replaced by
> `tennis_ball_v2_yolo26s` (mAP50 93.8%). The 2024 improvement plan
> was executed via the v2 retraining. See `models/ball_detection/README.md`
> for the current model.

## 2024-03-08: YOLO Model Performance Analysis & Improvement Plan

### Current Model Status
**Model:** tennis_ball_nearside_yolov11s  
**Training:** 200 epochs completed  
**Performance:**
- mAP@50: 75.1%
- mAP@50-95: 37.8%
- Input: 1280×1280

### Inference Testing Results
Tested model on recorded videos with various confidence thresholds.

**Key Findings:**
- **Confidence 0.7** gives the best result
- Minimum detection mistakes at this threshold  
- Very few detections above 0.8 confidence
- Many frames have ball undetected (low recall issue)

**Root Causes Identified:**
1. Extreme class imbalance - tennis balls appear infrequently in frames
2. Small object challenge - low IoU with predicted anchors
3. Insufficient training examples - few ball instances per image
4. No background images - model hasn't learned "no ball" scenarios
5. Confidence calibration issues - conservative estimates

### Three-Phase Improvement Plan

#### Phase 1: Quick Wins (1-2 days)
**Goal:** Reduce false positives, improve baseline confidence

1. **Add Background Images (5-10% of dataset)**
   - 50-100 images of court scenes without tennis balls
   - Court lines, empty courts, spectators, shadows
   - Expected: 40-60% reduction in false positives

2. **Copy-Paste Augmentation**
   - Extract ball crops from training images
   - Paste 2-5 additional balls per image
   - Vary scale 0.5-1.5x, random rotation ±15°
   - Expected: +15-20% confidence improvement, +7-10% mAP

3. **Enable GPU Inference**
   - Change device detection from OpenCV to PyTorch
   - Expected: 5-10x speedup

**Target:** Get 60% of true detections above 0.8 confidence

#### Phase 2: Confidence Calibration (1 week)
**Goal:** Achieve consistent 0.8+ confidence on true detections

4. **Enable Focal Loss**
   - Add focal loss with γ=1.5-2.0 to training
   - Focuses on hard negatives, improves calibration
   - Expected: +10-15% confidence improvement

5. **Use DIoU/CIoU Loss**
   - Replace standard IoU loss in bbox regression
   - Better bounding box quality → higher confidence

6. **Hard Negative Mining**
   - Collect false positives from validation (conf > 0.3)
   - Add as background images, retrain
   - Iterate 2-3 times

7. **Train Longer (300-400 epochs)**
   - Increase from 200 to 300-400 epochs
   - Use patience=50 for early stopping
   - Monitor for overfitting

**Target:** 70% of true detections above 0.8 confidence

#### Phase 3: Advanced Techniques (1-2 weeks)
**Goal:** Production-ready model with high precision and recall

8. **SAHI Integration (Slicing Aided Hyper Inference)**
   - Split frames into 256×256 overlapping slices (20% overlap)
   - Run detection on each slice, merge results
   - Critical for small objects like tennis balls
   - Expected: +3-5% mAP

9. **Test-Time Augmentation (TTA)**
   - Flip images + test at multiple scales
   - Average predictions
   - Trade-off: 2-3x slower inference
   - Expected: +1-2% mAP

10. **Temporal Smoothing**
    - Kalman filtering for video sequences
    - Track balls across frames
    - Reduce flickering, maintain identity

**Target:** 80% of true detections above 0.8, <5% false positives

### Copy-Paste Augmentation Recommendation

**What it is:** Artificially increase object instances by extracting ball crops and pasting them onto other images with proper blending.

**Why it helps:**
- Addresses class imbalance
- Increases small object diversity
- Improves anchor matching
- Better confidence calibration

**Implementation Options:**
1. `conradry/copy-paste-aug` (569 stars, integrates with albumentations)
2. Custom implementation for YOLO format
3. `itstechaj/copy-paste-augmentation` (YOLO-specific)

**Recommended Settings:**
```python
{
    "p": 0.5,                    # Apply to 50% of images
    "pct_objects_paste": 0.5,     # Paste 50% more objects
    "scale": (0.5, 1.5),         # Scale 0.5x to 1.5x
    "rotation": (-15, 15),       # Rotate ±15°
    "blend": "gaussian",         # Gaussian blending
    "sigma": 3                   # Blur sigma for edges
}
```

**Expected Impact:**
- Detection confidence: +15-20%
- mAP@50: +7-10%
- Small object recall: +10-15%

### Next Steps
**Immediate (This Week):**
- [ ] Create copy-paste augmentation script
- [ ] Collect/generate 50-100 background images
- [ ] Generate augmented training dataset
- [ ] Retrain model with augmented data (300 epochs)

**Reference:**
- Model: `models/ball_detection/weights/best.pt`
- Config: `models/ball_detection/config.yaml`
- Test Script: `processing/scripts/test_ball_detection.py`
- Training Source: `/projects/tennis-analytics/runs/tennis_ball/tennis_ball_nearside_yolov11s`

---

## 2026-03-18: Dataset Pipeline for Model Retraining

### Context

Decided to retrain the ball detection model from scratch using footage from the new **global shutter high-speed cameras** (90fps, monochrome). The existing model was trained on phone camera images where the ball appears as a motion blur — the new cameras capture a sharp, round ball in every frame, creating a domain shift that justifies full retraining rather than fine-tuning.

Full retraining plan: `docs/ball-detection-retraining-plan.md`

### Dataset Pipeline — Completed

Three scripts created to build the labeling dataset:

**`models/ball_detection/scripts/extract_frames.py`**
- Extracts frames from all MP4s in `recordings/2026-02-23/` (2 sessions × 3 cameras = 6 videos)
- Samples every 5th frame
- Outputs to `datasets/raw_frames/<camera_position>/`
- 12,021 total frames extracted across all cameras

**`models/ball_detection/scripts/serve_frames.py`**
- Serves `datasets/raw_frames/` over HTTP on port 9000
- Required so Label Studio (localhost:8080) can reference images by URL

**`models/ball_detection/scripts/upload_to_labelstudio.py`**
- Creates a Label Studio project via API
- Builds a JSON task list from all frame URLs (`http://localhost:9000/<camera>/<frame>.jpg`)
- Imports all tasks in a single API call to `POST /api/projects/{id}/import`

### Next Steps

#### 1. Auto-Annotation with Existing YOLO Model

Rather than labeling all 12,021 frames from scratch, use the existing `best.pt` model to generate initial bounding box predictions, then have a human verify and correct them in Label Studio.

**Script to create:** `models/ball_detection/scripts/auto_annotate.py`

- Run `best.pt` inference over all frames in `datasets/raw_frames/`
- For each detection above a low confidence threshold (e.g. 0.3), write a pre-annotation
- Upload predictions to Label Studio as pre-annotations via `POST /api/tasks/{id}/annotations/`
- Human reviews each frame: accept correct boxes, fix wrong ones, add missed balls, delete false positives

This should significantly reduce labeling time — frames where the model is correct need only a quick confirm.

#### 2. Image Preprocessing to Improve Ball Visibility

The existing model may struggle to auto-annotate because the new camera footage looks different from its training data. Preprocessing frames before running inference (and potentially before training) could help the ball stand out more.

**Script to create:** `models/ball_detection/scripts/preprocess_frames.py`

Candidate techniques to evaluate (camera is monochrome):
- **Contrast enhancement (CLAHE)** — improves local contrast, makes ball stand out against court surface
- **Sharpening** — reinforces the ball edge since global shutter captures it cleanly
- **Background subtraction** — subtract a static court background frame to isolate moving objects (ball, players)

Key question: whether to apply preprocessing only at inference time (for auto-annotation) or also bake it into training images. If baked into training, inference must also apply the same preprocessing — keep consistent.

---
