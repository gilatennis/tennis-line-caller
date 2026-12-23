import re
import shutil
from datetime import date
from pathlib import Path

import cv2

from linecaller.core import match_settings
from linecaller.live.prepare import video_state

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


def trash(paths: Paths, take_id: str) -> Path:
    """Move a take to deleted-takes/<take_id> beside recordings/ (still recoverable); returns the new path.

    Outside recordings/ on purpose: tools that scan recordings/ (training-frame extraction) must not find it."""
    src = resolve(paths, take_id)
    dst = paths.recordings.parent / "deleted-takes" / take_id
    if dst.exists():
        raise FileExistsError(f"{take_id} is already in the trash")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(src, dst)  # a plain rename fails when recordings/ is on another disk
    return dst


def live_calib_day(paths: Paths, cams) -> str:
    """The day whose calibration live calling uses for these cameras (one half): the newest up to today with
    any of them calibrated, so days are never mixed within a half; today when there is none."""
    today = date.today().isoformat()
    days = [d.name for d in paths.calibration.glob("????-??-??") if d.name <= today]
    return next((d for d in sorted(days, reverse=True)
                 if any((paths.calibration / d / f"cam{c}.json").is_file() for c in cams)), today)


def calib_dir(paths: Paths, take_id: str) -> Path:
    return paths.calibration / take_id.split("/")[0]


_CAM_RE = re.compile(r"^camera_(\d+)_.*\.mp4$")


def _videos(take_dir: Path) -> dict[int, Path]:
    out = {}
    for f in sorted(take_dir.glob("camera_*.mp4")):
        m = _CAM_RE.match(f.name)
        if m:
            out.setdefault(int(m.group(1)), f)
    return out


def video_of(take_dir: Path, cam: int) -> Path | None:
    return _videos(take_dir).get(cam)


def video_fps(video: Path) -> float | None:
    cap = cv2.VideoCapture(str(video))
    try:
        fps = cap.get(cv2.CAP_PROP_FPS)
    finally:
        cap.release()
    return round(fps, 3) if fps > 0 else None


def _duration(video: Path) -> float | None:
    cap = cv2.VideoCapture(str(video))
    try:
        n, fps = cap.get(cv2.CAP_PROP_FRAME_COUNT), cap.get(cv2.CAP_PROP_FPS)
    finally:
        cap.release()
    return round(n / fps, 2) if n > 0 and fps > 0 else None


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
            entry["video"] = video_state(t)
            vids = _videos(t) if entry["video"] == "ready" else {}  # half-written files can't be read
            entry["cameras"] = sorted(vids)
            entry["has_detections"] = (t / "analysis" / "detections.csv").is_file()
            entry["duration_s"] = _duration(vids[min(vids)]) if vids else None
            out.append(entry)
    return out
