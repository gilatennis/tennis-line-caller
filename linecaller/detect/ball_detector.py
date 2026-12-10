from pathlib import Path
from typing import Optional

import numpy as np
import torch
from ultralytics import YOLO

from linecaller.detect.ball_tracker import BallTracker
from linecaller.detect.detection_types import Detection


def _resolve_device(device: str) -> str:
    if device != "auto":
        return device
    if torch.cuda.is_available():
        return "0"
    if torch.backends.mps.is_available():
        return "mps"
    return "cpu"


class BallDetector:
    def __init__(
        self,
        model_path: str,
        imgsz: int = 1280,
        conf: float = 0.45,
        iou: float = 0.45,
        device: str = "auto",
        tracker: Optional[BallTracker] = None,
    ):
        self.model_path = Path(model_path)
        if not self.model_path.exists():
            raise FileNotFoundError(f"Ball detection model not found: {self.model_path}")
        self.device = _resolve_device(device)
        self.model = YOLO(str(self.model_path))
        self.imgsz = imgsz
        self.conf = conf
        self.iou = iou
        self.class_names = self.model.names
        self._enabled = True
        self._tracker = tracker

    @property
    def enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled

    def detect(self, frame: np.ndarray) -> list[Detection]:
        results = self.model(
            frame,
            imgsz=self.imgsz,
            conf=self.conf,
            iou=self.iou,
            device=self.device,
            verbose=False,
        )
        dets: list[Detection] = []
        if not results or results[0].boxes is None:
            return dets
        boxes = results[0].boxes
        for i in range(len(boxes)):
            xyxy = boxes.xyxy[i].tolist()
            conf_val = float(boxes.conf[i])
            cls_id = int(boxes.cls[i])
            dets.append(
                Detection(
                    camera_id=-1,
                    bbox_xyxy=xyxy,
                    confidence=conf_val,
                    class_id=cls_id,
                    class_name=self.class_names.get(cls_id, str(cls_id)),
                )
            )
        return dets

    def process(self, frames: dict[int, Optional[np.ndarray]], tick_num: int) -> dict[int, list[Detection]]:
        result: dict[int, list[Detection]] = {}
        if not self._enabled or not frames:
            return result

        cam_ids = sorted(frames.keys())
        if not cam_ids:
            return result

        if self._tracker is not None:
            infer_cam = cam_ids[tick_num % len(cam_ids)]
            for cam_id in cam_ids:
                frame = frames.get(cam_id)
                if frame is None:
                    result[cam_id] = []
                    continue
                if cam_id == infer_cam:
                    raw = self.detect(frame)
                    for d in raw:
                        d.camera_id = cam_id
                    result[cam_id] = self._tracker.update(cam_id, raw, dt=1.0)
                else:
                    result[cam_id] = self._tracker.predict(cam_id, dt=1.0)
            return result

        idx = tick_num % len(cam_ids)
        cam_id = cam_ids[idx]
        frame = frames.get(cam_id)
        if frame is None:
            return result

        raw = self.detect(frame)
        for d in raw:
            d.camera_id = cam_id
        result[cam_id] = raw
        return result
