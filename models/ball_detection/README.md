# Tennis Ball Detection Model

YOLO26s model trained for detecting tennis balls on the nearside of the court. Trained on Ultralytics Cloud Platform.

## Model Details

- **Architecture**: YOLO26s (small variant)
- **Input Size**: 1280x1280
- **Classes**: 1 (tennis-ball)
- **Framework**: Ultralytics YOLO

## Files

```
weights/
└── best.pt          # Trained model weights
config.yaml          # Inference configuration
README.md            # This file
```

## Performance Metrics

Latest run on Ultralytics Platform (dataset: tennis ball v2):

| Metric     | Value |
| ---------- | ----- |
| mAP@50     | 93.8% |
| mAP@50-95  | 62.6% |
| Precision  | 91.5% |
| Recall     | 83.2% |

Big jump over the previous YOLOv11s run (mAP@50 75.1% → 93.8%, mAP@50-95 37.8% → 62.6%). Driven by the v2 dataset (~2.2k labeled frames with leak-free 80/10/10 session splits), the newer YOLO26 backbone, and small-object-tuned hyperparameters.

## Training Details

- **Platform**: Ultralytics Cloud
- **Base Model**: yolo26s.pt (COCO pretrained)
- **Dataset**: tennis ball v2 — 2.2k images, 1 class (train 1.8k / val 221 / test 227)
- **Image Size**: 1280 (critical for ~5-20px targets at 1080p)
- **Optimizer**: AdamW, lr0=0.001, cosine LR, AMP
- **Epochs**: ~95 effective (early stopping, patience=30)
- **Augmentation**: tuned for grayscale monochrome input — `hsv_h=0`, `hsv_s=0`, `hsv_v=0.4`, `flipud=0`, `mosaic=0.5`, `close_mosaic=15`, `copy_paste=0.3`
- **Loss weights**: `box=7.5`, `cls=0.5`, `dfl=1.5` — favor box regression for tiny objects

Full hyperparameter rationale: see `TRAINING_BEST_PRACTICES.md`. Cloud training setup: see `CLOUD_TRAINING_PLAN.md`.
training details can be seen here: <https://platform.ultralytics.com/kevin-janada/tennis-line-caller/exp>

## Usage

```python
from ultralytics import YOLO

# Load model
model = YOLO('models/ball_detection/weights/best.pt')

# Run inference (match training imgsz for best recall)
results = model('path/to/image.jpg', conf=0.5, imgsz=1280)
```

Test on a video file:

```bash
python processing/scripts/test_ball_detection.py <video.mp4> \
  --model models/ball_detection/weights/best.pt \
  --mode playback --imgsz 1280 --conf 0.5
```

## Inference Parameters

See `config.yaml` for tunable inference settings:

- `confidence_threshold`: 0.25 matches platform default; raise to 0.5+ for fewer false positives
- `iou_threshold`: 0.7 (NMS threshold)
- `max_detections`: 300 (per image)

## Notes

- Trained on nearside court views only; farside may need a separate model
- Camera feed is grayscale monochrome (global shutter, 90fps) — replicated to 3-channel at inference time
- Always run inference at `imgsz=1280` to match training; lower sizes sharply degrade recall on small balls
