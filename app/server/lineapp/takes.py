import re
from pathlib import Path

import match_settings

from .config import Paths

TAKE_RE = r"^\d{4}-\d{2}-\d{2}/\d{2}-\d{2}-\d{2}$"


class TakeNotFound(Exception):
    pass


def resolve(paths: Paths, take_id: str) -> Path:
    """The take directory for `take_id`; TakeNotFound if malformed, missing or excluded."""
    if not isinstance(take_id, str) or not re.match(TAKE_RE, take_id):
        raise TakeNotFound(take_id)
    d = paths.recordings / take_id
    if not d.is_dir():
        raise TakeNotFound(take_id)
    try:
        excluded = match_settings.is_excluded(d)
    except ValueError:
        excluded = False  # invalid take.json: still resolvable, callers surface the error
    if excluded:
        raise TakeNotFound(take_id)
    return d


def calib_dir(paths: Paths, take_id: str) -> Path:
    return paths.calibration / take_id.split("/")[0]


def list_takes(paths: Paths) -> list[dict]:
    """Takes newest first, excluded skipped; a take with an invalid take.json carries an "error"."""
    out = []
    if not paths.recordings.is_dir():
        return out
    for day in sorted((p for p in paths.recordings.iterdir() if p.is_dir()), reverse=True):
        for t in sorted((p for p in day.iterdir() if p.is_dir()), reverse=True):
            take_id = f"{day.name}/{t.name}"
            if not re.match(TAKE_RE, take_id):
                continue
            entry = {"id": take_id}
            try:
                if match_settings.is_excluded(t):
                    continue
                entry["mode"] = match_settings.load_mode(t)
            except ValueError as e:
                entry["error"] = str(e)
            out.append(entry)
    return out
