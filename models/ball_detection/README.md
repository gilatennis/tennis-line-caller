# Tennis Ball Detection Model

YOLO26s model trained for detecting tennis balls on the nearside of the court. Trained on Ultralytics Cloud Platform.

## Model Details

- **Architecture**: YOLO26s (small variant)
- **Input Size**: 1280×1280
- **Classes**: 1 (tennis-ball)
- **Weights**: 19.4 MB on disk
- **Framework**: Ultralytics 8.4.37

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

Inference latency on the RX 6700 XT (ROCm 6.3, 100 runs, imgsz=1280): 19.86 ms mean,
20.68 ms p95.

Big jump over the previous YOLOv11s run (mAP@50 75.1% → 93.8%, mAP@50-95 37.8% → 62.6%). Driven by the v2 dataset (~2.2k labeled frames with leak-free 80/10/10 session splits), the newer YOLO26 backbone, and small-object-tuned hyperparameters.

## Training Details

- **Platform**: Ultralytics Cloud (RTX A4500, $0.22)
- **Base Model**: yolo26s.pt (COCO pretrained)
- **Dataset**: tennis-ball-v2 — 2.2k images, 1 class (train 1,798 / val 221 / test 229)
- **Image Size**: 1280 (critical for ~5-20px targets at 720p)
- **Optimizer**: AdamW, lr0=0.001, cosine LR, AMP
- **Batch Size**: 16
- **Epochs**: 136 (stopped early, patience=30 from 150 planned)
- **Augmentation**: tuned for grayscale monochrome input — `hsv_h=0`, `hsv_s=0`, `degrees=5`, `mosaic=0.5`, `close_mosaic=15`, `mixup=0.1`, `copy_paste=0.3`
- **Loss weights**: `box=7.5`, `cls=0.5` — favor box regression for tiny objects

Training command (requires ultralytics≥8.4.48):
```bash
yolo train device=1 \
  model=ul://ultralytics/yolo26/yolo26s \
  data=ul://kevin-janada/datasets/tennis-ball-v2 \
  project=kevin-janada/tennis-line-caller name=exp \
  lr0=0.001 optimizer=AdamW \
  hsv_h=0 hsv_s=0 degrees=5 \
  mosaic=0.5 mixup=0.1 copy_paste=0.3 \
  epochs=150 batch=16 imgsz=1280 patience=30 \
  cos_lr=True close_mosaic=15
```

Full hyperparameter rationale: see `TRAINING_BEST_PRACTICES.md`. Cloud training setup (historical): `docs/history/cloud-training-plan.md`.
Training details: <https://platform.ultralytics.com/kevin-janada/tennis-line-caller/exp>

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
python linecaller/scripts/test_ball_detection.py <video.mp4> \
  --model models/ball_detection/weights/best.pt \
  --mode playback --imgsz 1280 --conf 0.5
```

## Inference Parameters

The line-calling code does not read `config.yaml`. Its settings are set in code
(`linecaller/detect/ball_detector.py`, `linecaller/speed/batch_detector.py`): confidence 0.45, IoU 0.45,
`imgsz` 1280.

`config.yaml` holds the model's own suggested values:

- `confidence_threshold`: 0.5
- `iou_threshold`: 0.7 (NMS threshold)
- `max_detections`: 300 (per image)
- `imgsz`: 1280 matches training; lower (e.g. 640) is ~4× faster but reduces small-ball recall

## Notes

- Trained on nearside court views only; farside may need a separate model
- Camera feed is grayscale monochrome (global shutter; v2 training data was 90fps, the live system streams 60fps) — replicated to 3-channel at inference time
- No color augmentation in training (`hsv_h=0, hsv_s=0`) — model already expects grayscale-like input
- Live calling also runs at `imgsz=1280` (fp16, one half's 3 cameras in one call, about 29 sets/s). At 640 px too many balls are lost (`docs/speed-benchmark.md`)
