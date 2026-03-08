# Tennis Ball Detection Model

YOLOv11s model trained for detecting tennis balls on the nearside of the court.

## Model Details

- **Architecture**: YOLOv11s (small variant)
- **Input Size**: 1280x1280
- **Classes**: 1 (tennis-ball)
- **Framework**: Ultralytics YOLO

## Files

```
weights/
└── best.pt          # Trained model weights (19MB)
config.yaml          # Inference configuration
README.md            # This file
```

## Performance Metrics

From final training epoch (200/200):

| Metric | Value |
|--------|-------|
| mAP@50 | 75.1% |
| mAP@50-95 | 37.8% |

## Training Details

- **Training Duration**: 200 epochs
- **Dataset**: yolo-tennis-ball-dataset-nearside
- **Base Model**: yolo11s.pt (pretrained)
- **Image Size**: 1280

## Usage

```python
from ultralytics import YOLO

# Load model
model = YOLO('models/ball_detection/weights/best.pt')

# Run inference
results = model('path/to/image.jpg', conf=0.5)
```

## Inference Parameters

See `config.yaml` for tunable inference settings:
- `confidence_threshold`: 0.5 (adjust based on precision/recall needs)
- `iou_threshold`: 0.7 (NMS threshold)
- `max_detections`: 300 (per image)

## Notes

- This model is trained specifically for nearside court views
- For farside views, a separate model may be needed
- Model expects RGB input at 1280x1280 resolution
