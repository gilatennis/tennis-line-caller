"""Where the repo's data lives. The only module that works out locations from its own path."""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
CAMERAS_JSON = REPO_ROOT / "cameras.json"
RECORDINGS = REPO_ROOT / "recordings"
CALIBRATION = REPO_ROOT / "calibration"
EVAL_DIR = REPO_ROOT / "eval"
MODEL_WEIGHTS = REPO_ROOT / "models" / "ball_detection" / "weights" / "best.pt"
