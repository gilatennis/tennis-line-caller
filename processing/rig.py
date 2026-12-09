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
    cameras: tuple[Camera, ...]

    @property
    def ids(self) -> tuple[int, ...]:
        return tuple(sorted(c.id for c in self.cameras))

    def half_of(self, camera_id: int) -> str:
        for c in self.cameras:
            if c.id == camera_id:
                return c.half
        raise KeyError(f"unknown camera id {camera_id}")

    def by_position(self) -> dict[str, Camera]:
        return {c.position: c for c in self.cameras}


def _half_of_position(camera_id: int, position: str) -> str:
    if "_NEAR" in position:
        return "near"
    if "_FAR" in position:
        return "far"
    raise ValueError(f"camera {camera_id}: position {position!r} is neither NEAR nor FAR")


@lru_cache(maxsize=None)
def _load(path: str) -> Rig:
    entries = json.loads(Path(path).read_text())["cameras"]
    cams, seen = [], set()
    for e in entries:
        for key in ("id", "position"):
            if key not in e:
                raise ValueError(f"{path}: camera entry {e!r} has no {key!r}")
        cam_id = int(e["id"])
        if cam_id in seen:
            raise ValueError(f"{path}: duplicate camera id {cam_id}")
        seen.add(cam_id)
        cams.append(Camera(cam_id, e["position"], _half_of_position(cam_id, e["position"])))
    return Rig(tuple(cams))


def load_rig(path: str | Path | None = None) -> Rig:
    """Load the rig from `path` (default: <repo root>/cameras.json). Cached per path."""
    return _load(str(Path(path).resolve()) if path is not None else str(_DEFAULT_PATH))


def half_of_camera(camera_id: int) -> str:
    return load_rig().half_of(camera_id)
