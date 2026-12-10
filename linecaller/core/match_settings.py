"""Per-take settings: recordings/<session>/<take>/take.json.

  {"mode": "doubles", "camera_moves": {"0": 4508}, "excluded": true, "note": "why"}

Every key is optional; no file means singles, no moves, not excluded.
  mode          "singles" or "doubles". A command-line override wins over the file.
  camera_moves  {"<camera>": <first frame after the move>}. A camera listed here was
                bumped mid-take; its court calibration is not valid from that frame
                on, so its detections are ignored and no court lines are drawn.
  excluded      true hides the take from lists and scoring.
  note          free text.
"""
import json
import os
import tempfile
from pathlib import Path

from linecaller.core import court
import pandas as pd
from linecaller.core import rig

TAKE_FILE = "take.json"
KEYS = ("mode", "camera_moves", "excluded", "note")
OLD_FILES = ("match.json", "camera_moves.json")
DEFAULT_MODE = "singles"


def load_take(take_dir) -> dict:
    """The raw contents of a take's take.json; {} if there is none."""
    take_dir = Path(take_dir)
    for name in OLD_FILES:
        if (take_dir / name).exists():
            raise ValueError(f"{take_dir / name}: old settings file; run tools/migrate_take_json.py "
                             f"to move it into {TAKE_FILE}")
    p = take_dir / TAKE_FILE
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text())
    except json.JSONDecodeError as e:
        raise ValueError(f"{p}: not valid JSON ({e})")
    if not isinstance(data, dict):
        raise ValueError(f"{p}: expected an object like {{\"mode\": \"doubles\"}}")
    check_take(data, p)
    return data


def check_take(data: dict, where) -> None:
    """Raise ValueError unless data is a valid take.json body (keys, mode, camera_moves)."""
    unknown = sorted(set(data) - set(KEYS))
    if unknown:
        raise ValueError(f"{where}: unknown key {unknown[0]!r}, expected one of {KEYS}")
    if "mode" in data and data["mode"] not in court.MODES:
        raise ValueError(f"{where}: bad mode {data['mode']!r}, expected one of {court.MODES}")
    if "excluded" in data and not isinstance(data["excluded"], bool):
        raise ValueError(f"{where}: bad excluded {data['excluded']!r}, expected true or false")
    if "note" in data and not isinstance(data["note"], str):
        raise ValueError(f"{where}: bad note {data['note']!r}, expected a string")
    _parse_moves(data.get("camera_moves", {}), where)


def update_take(take_dir, **changes) -> Path:
    """Merge changes into take.json (written atomically); returns its path."""
    take_dir = Path(take_dir)
    p = take_dir / TAKE_FILE
    data = {**load_take(take_dir), **changes}
    check_take(data, p)
    fd, tmp = tempfile.mkstemp(dir=take_dir, prefix=".take-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(data, indent=2) + "\n")
        os.chmod(tmp, 0o644)
        os.replace(tmp, p)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return p


def load_mode(take_dir, override=None) -> str:
    """Match mode for a take: override if given, else take.json, else singles."""
    mode = override if override is not None else load_take(take_dir).get("mode", DEFAULT_MODE)
    if mode not in court.MODES:
        raise ValueError(f"bad mode {mode!r}, expected one of {court.MODES}")
    return mode


def save_mode(take_dir, mode) -> Path:
    return update_take(take_dir, mode=mode)


def is_excluded(take_dir) -> bool:
    return load_take(take_dir).get("excluded", False) is True


def _parse_moves(data, p) -> dict:
    if not isinstance(data, dict):
        raise ValueError(f"{p}: camera_moves: expected an object like {{\"0\": 4508}}")
    moves = {}
    for k, v in data.items():
        if not (isinstance(k, str) and k.isdigit() and int(k) in rig.load_rig().ids):
            raise ValueError(f"{p}: bad camera {k!r}")
        if isinstance(v, bool) or not isinstance(v, int) or v < 0:
            raise ValueError(f"{p}: bad frame {v!r} for camera {k}")
        moves[int(k)] = v
    return moves


def load_camera_moves(take_dir) -> dict:
    """{camera_id: first invalid frame} for a take; {} if none."""
    return _parse_moves(load_take(take_dir).get("camera_moves", {}), Path(take_dir) / TAKE_FILE)


def calibration_valid(moves, cam, frame):
    return cam not in moves or frame < moves[cam]


def drop_moved(df, moves):
    """Rows of a detections frame (camera_id, frame) whose camera had not moved yet."""
    if not moves:
        return df
    keep = [calibration_valid(moves, int(c), f) for c, f in zip(df["camera_id"], df["frame"])]
    return df[pd.Series(keep, index=df.index, dtype=bool)]
