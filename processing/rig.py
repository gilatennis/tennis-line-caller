"""Camera rig: which half of the court each camera watches, from cameras.json positions."""
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

_DEFAULT_PATH = Path(__file__).resolve().parent.parent / "cameras.json"


@dataclass(frozen=True)
class Camera:
    id: int
    position: str
    half: str  # "near" | "far"


@dataclass(frozen=True)
class Rig:
    cameras: tuple

    @property
    def ids(self):
        return tuple(sorted(c.id for c in self.cameras))

    def half_of(self, camera_id):
        for c in self.cameras:
            if c.id == camera_id:
                return c.half
        raise KeyError(f"unknown camera id {camera_id}")

    def by_position(self):
        return {c.position: c for c in self.cameras}


def _half_of_position(camera_id, position):
    if "_NEAR" in position:
        return "near"
    if "_FAR" in position:
        return "far"
    raise ValueError(f"camera {camera_id}: position {position!r} is neither NEAR nor FAR")


@lru_cache(maxsize=None)
def _load(path):
    entries = json.loads(Path(path).read_text())["cameras"]
    cams = tuple(Camera(int(e["id"]), e["position"], _half_of_position(e["id"], e["position"]))
                 for e in entries)
    return Rig(cams)


def load_rig(path=None):
    """Load the rig from `path` (default: <repo root>/cameras.json). Cached per path."""
    return _load(str(Path(path).resolve()) if path is not None else str(_DEFAULT_PATH))


def half_of_camera(camera_id):
    return load_rig().half_of(camera_id)
