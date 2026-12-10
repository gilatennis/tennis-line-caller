"""One definition of the per-take stage files: columns, units, and validated readers.

detections.csv -> moving.csv, rallies.csv -> calls.csv. Writers take their column
order from here; readers fail with a SchemaError naming the file and the missing
columns instead of a KeyError deep in the pipeline.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import pandas as pd


@dataclass(frozen=True)
class Column:
    name: str
    unit: str
    doc: str


class SchemaError(ValueError):
    """A stage file is empty or lacks required columns."""


DETECTIONS: tuple[Column, ...] = (
    Column("camera_id", "", "camera that saw the ball"),
    Column("frame", "frames", "frame index from take start"),
    Column("kind", "", "row kind: det (detection) or another per-frame marker"),
    Column("cx", "px", "ball centre x in the camera image"),
    Column("cy", "px", "ball centre y in the camera image"),
    Column("conf", "", "detector confidence"),
    Column("track_id", "", "tracker id, empty when untracked"),
)

# moving.csv is detections.csv with the static detections removed (written without `static`)
MOVING: tuple[Column, ...] = DETECTIONS

RALLIES: tuple[Column, ...] = (
    Column("rally", "", "rally number, from 1"),
    Column("start", "frames", "first frame of the rally"),
    Column("end", "frames", "end frame, exclusive"),
    Column("start_s", "s", "start time from take start"),
    Column("dur_s", "s", "rally duration"),
    Column("cams", "", "space-separated cameras that saw the rally"),
)

CALLS_BASE: tuple[Column, ...] = (
    Column("event", "", "bounce number within the take"),
    Column("rally", "", "rally the bounce belongs to"),
    Column(
        "t", "frames since take start, fractional", "bounce time (not renamed: eval/bounces.json and every tool use t)"
    ),
    Column("half", "", "court half of the bounce: near or far"),
    Column("cams", "", "space-separated cameras that agreed on the bounce"),
    Column("x", "m", "court x of the combined bounce"),
    Column("z", "m", "court z of the combined bounce"),
    Column("spread", "m", "spread of the per-camera positions"),
    Column("agree_min_spread", "m", "smallest spread over camera subsets that agree"),
    Column("agree_offset", "frames", "offset (f - t) of the frame where the agreeing cameras are closest"),
    Column("signed_distance", "m", "signed distance to the in-play boundary for the mode; negative is inside"),
    Column("call", "", "IN, OUT or a fault call"),
    Column("flags", "", "space-separated review flags"),
    Column("mode", "", "match mode: singles or doubles"),
    Column("rejected", "", "why the event is not announced (a reject flag or air_ball), empty if kept"),
    Column("ground_gap", "m", "single-camera events: best agreement with another camera"),
    Column("ground_n", "", "other cameras that shared a frame with the bounce camera"),
    Column("ground_air", "", "other cameras that saw the ball only above their horizon near the bounce"),
)

# every historical calls.csv has these
_CALLS_REQUIRED = ["event", "rally", "t", "half", "cams", "x", "z", "signed_distance", "call", "flags"]


def names(cols: Iterable[Column]) -> list[str]:
    """The column names, in order."""
    return [c.name for c in cols]


def calls_columns(camera_ids: Iterable[int]) -> list[str]:
    """calls.csv header: the base columns, then x_cam<i>, z_cam<i> for each camera."""
    return names(CALLS_BASE) + [f"{a}_cam{n}" for n in camera_ids for a in "xz"]


def _read(path: str | Path, required: list[str]) -> pd.DataFrame:
    try:
        df = pd.read_csv(path)
    except pd.errors.EmptyDataError:
        raise SchemaError(f"{path}: empty file (no header)") from None
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise SchemaError(f"{path}: missing columns {missing}")
    return df


def read_detections(path: str | Path) -> pd.DataFrame:
    return _read(path, names(DETECTIONS))


def read_moving(path: str | Path) -> pd.DataFrame:
    return _read(path, names(MOVING))


def read_rallies(path: str | Path) -> pd.DataFrame:
    return _read(path, names(RALLIES))


def read_calls(path: str | Path) -> pd.DataFrame:
    return _read(path, _CALLS_REQUIRED)
