"""Per-take match settings: recordings/<session>/<take>/match.json.

  {"mode": "singles"}   or   {"mode": "doubles"}

No file means singles. A command-line override wins over the file.
"""
import json
from pathlib import Path

import court
import pandas as pd
import rig

FILENAME = "match.json"
DEFAULT_MODE = "singles"


def load_mode(take_dir, override=None):
    """Match mode for a take: override if given, else match.json, else singles."""
    if override is not None:
        mode = override
    else:
        p = Path(take_dir) / FILENAME
        if not p.exists():
            return DEFAULT_MODE
        try:
            data = json.loads(p.read_text())
        except json.JSONDecodeError as e:
            raise ValueError(f"{p}: not valid JSON ({e})")
        if not isinstance(data, dict) or "mode" not in data:
            raise ValueError(f"{p}: expected an object with a \"mode\" key")
        mode = data["mode"]
    if mode not in court.MODES:
        raise ValueError(f"bad mode {mode!r}, expected one of {court.MODES}")
    return mode


def save_mode(take_dir, mode):
    if mode not in court.MODES:
        raise ValueError(f"bad mode {mode!r}, expected one of {court.MODES}")
    p = Path(take_dir) / FILENAME
    p.write_text(json.dumps({"mode": mode}) + "\n")
    return p


# --- camera moves -----------------------------------------------------------
# recordings/<session>/<take>/camera_moves.json: {"<camera>": <first frame after the move>}
# A camera listed here was bumped mid-take; its court calibration is not valid
# from that frame on, so its detections are ignored and no court lines are drawn.

MOVES_FILENAME = "camera_moves.json"


def load_camera_moves(take_dir):
    """{camera_id: first invalid frame} for a take; {} without the file."""
    p = Path(take_dir) / MOVES_FILENAME
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text())
    except json.JSONDecodeError as e:
        raise ValueError(f"{p}: not valid JSON ({e})")
    if not isinstance(data, dict):
        raise ValueError(f"{p}: expected an object like {{\"0\": 4508}}")
    moves = {}
    for k, v in data.items():
        if not (isinstance(k, str) and k.isdigit() and int(k) in rig.load_rig().ids):
            raise ValueError(f"{p}: bad camera {k!r}")
        if isinstance(v, bool) or not isinstance(v, int) or v < 0:
            raise ValueError(f"{p}: bad frame {v!r} for camera {k}")
        moves[int(k)] = v
    return moves


def calibration_valid(moves, cam, frame):
    return cam not in moves or frame < moves[cam]


def drop_moved(df, moves):
    """Rows of a detections frame (camera_id, frame) whose camera had not moved yet."""
    if not moves:
        return df
    keep = [calibration_valid(moves, int(c), f) for c, f in zip(df["camera_id"], df["frame"])]
    return df[pd.Series(keep, index=df.index, dtype=bool)]
