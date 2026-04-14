# YOLO Training Best Practices — Tennis Ball Detection (Grayscale)

Context: monochrome global-shutter camera, 90 fps, tennis ball = tiny object
(often 5–20 px across on a 1080p frame). Goal: reliable detection for line-calling.

---

## 1. Dataset

### Size & balance

- **Min ~1500 images/class, ~10k instances/class** for a robust model (Ultralytics
  YOLOv5 "Tips for Best Training Results" guidance). Fewer works if variety is high.
- **Background images: ~10% of dataset** — frames with *no* ball. Cuts false
  positives (net cords, line markings, shoe laces, shadows). YOLO accepts
  empty label files or missing labels for background.
- **Variety > volume.** Capture every court surface, lighting, ball speed,
  occlusion, bounce phase, and camera angle you expect at inference.

### Labels

- Tight boxes, **every** visible ball in every frame (unlabeled ball = hard
  negative → model learns to suppress balls).
- Consistent box style: include motion-blur streak or only the ball core?
  Pick one and stay consistent.
- Sanity-check labels with `yolo val` visualizations before long training runs.

### Splits

- 80/10/10 train/val/test. **No frame leakage**: split by *rally* or *video
  clip*, not by random frame — consecutive frames are near-duplicates and will
  inflate val metrics.

---

## 2. Grayscale Input

YOLO (Ultralytics) defaults to 3-channel RGB. Two viable options:

### Option A — Replicate to 3 channels (easiest)

- Feed the grayscale image as 3 identical channels.
- Keeps COCO-pretrained weights fully usable (stem expects `ch=3`).
- Zero code changes. Recommended starting point.
- Cost: ~3× memory vs. true 1-ch at the stem (negligible overall).

### Option B — True single-channel (`ch=1`)

- Ultralytics supports `ch=1` via model YAML / `Model(cfg, ch=1, nc=nc)`.
- Dataset YAML: add `channels: 1`.
- Pretrained weights: load with `strict=False`; the first conv layer is
  reinitialized (stem shape mismatch), rest of backbone transfers. Use
  `intersect_dicts` to copy matching tensors.
- Alternative: average the 3 pretrained stem filters across the channel dim
  → init 1-ch stem with that mean. Preserves more of the pretraining signal
  than random init.
- Ultralytics also ships a **COCO8-Grayscale** dataset as a reference config.

**Recommendation for this project:** start with Option A. Only move to `ch=1`
if inference latency on the target device forces it — the accuracy gap is
usually small and the engineering cost is real.

---

## 3. Small-Object Tactics (the critical section)

A tennis ball at 10 m is maybe 8 px across. YOLO's default P3/P4/P5 heads
detect objects down to ~8 px on P3 (stride 8). That's the floor. Below that,
the ball vanishes into a single feature cell.

### imgsz — bigger is the single biggest lever

- Default `imgsz=640` is **too small**. Train and infer at **`imgsz=1280` or
  higher** (1536, 1920) if VRAM allows.
- YOLO does **not** tile — it resizes the whole frame. So native capture
  resolution matters: don't downsample before training.
- Keep train `imgsz` = inference `imgsz`. Changing it at inference degrades
  small-object recall.

### Add a P2 detection head (stride 4)

- Modify the model YAML to add a P2 head. Detects objects down to ~4 px.
- Documented in Ultralytics discussion #6573 as the standard fix for
  very-small-object tasks.
- Cost: slower training, ~15–30% more FLOPs, more memory. Worth it for ball.

### Anchors (if using anchor-based variant)

- Run `kmeans` on your label boxes. Default COCO anchors are too large.
- YOLOv8 is anchor-free — skip this. YOLOv5/YOLOv7 — re-cluster.

### Tiling / SAHI at inference

- If ball is still tiny even at `imgsz=1920`, use **SAHI** (Slicing Aided
  Hyper Inference) for inference: crop → detect → merge. Training stays
  standard.

### Mosaic augmentation — tune carefully

- Mosaic helps generalize but **shrinks objects** further. For tiny targets,
  **disable mosaic in the final ~10 epochs** (`close_mosaic=10`, default).
  Consider lowering mosaic probability overall (`mosaic=0.5`).
- `copy_paste` augmentation helps: pastes extra ball instances into frames
  → more positive samples per image. Start `copy_paste=0.3`.

---

## 4. Model Choice

- **YOLOv8s or YOLOv8m** = good default. Start small, scale up only if
  val metrics plateau.
- YOLOv8n: only if inference device is very constrained. Tiny model + tiny
  object is a bad combo.
- YOLOv8l / x: diminishing returns unless dataset is large (>20k labeled
  instances). Overkill for early iterations.
- YOLOv10 / YOLO11: newer heads, slightly better small-object recall in
  recent benchmarks. Safe to try if tooling supports it.

Transfer-learning from COCO weights is strongly recommended even for
grayscale — the backbone learns edges, textures, motion patterns that
generalize across color spaces.

---

## 5. Hyperparameters (starting point)

```yaml
# yolo train args
model: yolov8s.pt
data: tennis_ball.yaml
imgsz: 1280
epochs: 150
batch: 16          # auto-batch: batch=-1
patience: 30       # early stop on val plateau
optimizer: SGD     # or AdamW for small datasets
lr0: 0.01          # SGD default; AdamW use 0.001
lrf: 0.01          # final LR = lr0 * lrf (cosine)
momentum: 0.937
weight_decay: 0.0005
warmup_epochs: 3
cos_lr: true
amp: true          # mixed precision — free speedup
cache: ram         # if dataset fits; else 'disk'

# Augmentation
hsv_h: 0.0         # grayscale — hue useless
hsv_s: 0.0         # grayscale — saturation useless
hsv_v: 0.4         # brightness jitter stays
degrees: 5.0
translate: 0.1
scale: 0.5
fliplr: 0.5
flipud: 0.0        # court has up/down orientation — don't flip vertically
mosaic: 0.5
close_mosaic: 15
mixup: 0.1
copy_paste: 0.3

# Loss weights — bias toward box regression for tiny objects
box: 7.5
cls: 0.5
dfl: 1.5
```

### Why these

- `hsv_h`/`hsv_s = 0`: no color information in grayscale — these augments
  are no-ops at best, noise at worst.
- `flipud = 0`: ball trajectory has gravity. Vertical flip creates
  physically impossible frames.
- `close_mosaic = 15`: longer clean-finetune tail helps small-object recall.
- `box = 7.5` (default): box loss already dominates. Raise further
  (`box=10`) only if val box-loss plateaus high.

---

## 6. Training Protocol

1. **Smoke test**: 1 epoch, 100 images, verify data loader + labels render
   correctly (`yolo train ... plots=True`, inspect `train_batch0.jpg`).
2. **Baseline**: YOLOv8s, `imgsz=1280`, 50 epochs, no P2, default augs.
   Record mAP50 and mAP50-95 for the ball class.
3. **Iterate one knob at a time**:
   - Add P2 head → compare.
   - Raise `imgsz` → compare.
   - Add `copy_paste` → compare.
4. **Track with Ultralytics runs/ dir** or W&B. Don't trust eyeballs —
   small-object gains are 1–3 mAP and invisible without numbers.
5. **Val metric to watch**: **mAP50** and **recall** (not mAP50-95). Tiny
   objects rarely hit IoU 0.75; recall is what matters for line calls —
   missing a ball is worse than a loose box.

---

## 7. Inference-Time Considerations

- `conf` threshold: lower than default (`0.1–0.25`) — tiny objects have
  lower confidence. Filter false positives downstream (e.g., trajectory
  continuity across the 90 fps stream).
- `iou` (NMS): default `0.7` fine. Balls don't overlap.
- `imgsz` at inference = `imgsz` at training. Don't shrink.
- Temporal smoothing: at 90 fps, a per-frame detector + Kalman filter or
  simple IoU tracker eliminates most single-frame misses.

---

## 8. Red Flags During Training

| Symptom | Likely cause |
|---|---|
| mAP50 high, mAP50-95 low | Boxes loose — tighten labels, raise `box` loss |
| Val loss diverges, train drops | Overfitting — more data, raise `weight_decay`, shorten epochs |
| Many false positives on net/lines | Add background images, retrain |
| Recall drops late in training | Mosaic artifacts — lower `mosaic` prob |
| Ball missed when blurred | Add motion-blur aug, capture more blur data |

---

## 9. Key References

- [Ultralytics Tips for Best Training Results (YOLOv5)](https://docs.ultralytics.com/yolov5/tutorials/tips_for_best_training_results/)
- [Ultralytics Model Training Tips](https://docs.ultralytics.com/guides/model-training-tips/)
- [Small-object detection discussion #6573](https://github.com/orgs/ultralytics/discussions/6573)
- [YOLOv8 small-object issue #14330](https://github.com/ultralytics/ultralytics/issues/14330)
- [Grayscale training issue #948](https://github.com/ultralytics/ultralytics/issues/948)
- [COCO8-Grayscale dataset](https://docs.ultralytics.com/datasets/detect/coco8-grayscale/)
- [YOLO-Ball paper (2026)](https://journals.sagepub.com/doi/abs/10.1177/17543371261423768) — tennis ball under occlusion/motion blur
- [SAHI — Slicing Aided Hyper Inference](https://github.com/obss/sahi)
