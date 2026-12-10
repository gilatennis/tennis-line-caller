from dataclasses import dataclass


@dataclass
class Detection:
    camera_id: int
    bbox_xyxy: list[float]
    confidence: float
    class_id: int
    class_name: str = ""
    track_id: int = -1
    vx: float = 0.0
    vy: float = 0.0
    status: str = ""
    age: int = 0
