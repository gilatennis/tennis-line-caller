from dataclasses import dataclass
from typing import Optional
import numpy as np


@dataclass
class Detection:
  camera_id: int
  bbox_xyxy: list[float]
  confidence: float
  class_id: int
  class_name: str = ""
