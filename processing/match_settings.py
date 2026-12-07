"""Per-take match settings: recordings/<session>/<take>/match.json.

  {"mode": "singles"}   or   {"mode": "doubles"}

No file means singles. A command-line override wins over the file.
"""
import json
from pathlib import Path

import court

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
