import cv2
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from sqlalchemy.orm import Session

from linecaller.core import rig as rig_mod
from linecaller.core.calib_session import read_frame
from linecaller.core.calibration import load_calibration
from linecaller.core.court_draw import draw_court_overlay

from .. import store, takes
from ..config import Paths
from ..deps import get_camera_monitor, get_discovery, get_paths, get_session

router = APIRouter()


def _take_dir(paths: Paths, s: Session, take: str | None):
    take = take or store.get_setting(s, "take")
    if not take:
        raise HTTPException(422, "take is required (query parameter or the take setting)")
    return take, takes.resolve(paths, take)


def _calibration_file(paths: Paths, take: str, cam: int):
    return takes.calib_dir(paths, take) / f"cam{cam}.json"


@router.get("/cameras")
def list_cameras(take: str | None = None, paths: Paths = Depends(get_paths)):
    """The rig's cameras with a take's videos and calibration, or, without a take, with the calibration live
    calling would use (each half's newest: calib_day)."""
    d = takes.resolve(paths, take) if take else None
    rig = sorted(rig_mod.load_rig(paths.rig_file).cameras, key=lambda c: c.id)
    if take:
        days = {c.half: take.split("/")[0] for c in rig}
    else:
        days = {h: takes.live_calib_day(paths, [c.id for c in rig if c.half == h]) for h in {c.half for c in rig}}
    out = []
    for c in rig:
        video = takes.video_of(d, c.id) if d else None
        cal_file = paths.calibration / days[c.half] / f"cam{c.id}.json"
        rms = None
        if cal_file.is_file():
            try:
                rms = load_calibration(cal_file).rms_px
            except (ValueError, KeyError, OSError):
                pass
        out.append(
            {
                "id": c.id,
                "position": c.position,
                "half": c.half,
                "has_video": video is not None,
                "fps": takes.video_fps(video) if video else None,
                "calibrated": cal_file.is_file(),
                "rms_px": rms,
                "calib_day": days[c.half],
            }
        )
    return out


@router.get("/cameras/{cam}/frame")
def camera_frame(
    cam: int,
    take: str | None = None,
    n: int = 0,
    overlay: int = Query(0, ge=0, le=1),
    s: Session = Depends(get_session),
    paths: Paths = Depends(get_paths),
):
    take, d = _take_dir(paths, s, take)
    if takes.video_of(d, cam) is None:
        raise HTTPException(404, f"camera {cam} has no video in {take}")
    try:
        img, _ = read_frame(d, cam, n)
    except ValueError as e:
        raise HTTPException(404, str(e))
    cal_file = _calibration_file(paths, take, cam)
    if overlay and cal_file.is_file():
        img = draw_court_overlay(img, load_calibration(cal_file))
    ok, buf = cv2.imencode(".jpg", img)
    if not ok:
        raise HTTPException(500, "jpeg encoding failed")
    return Response(buf.tobytes(), media_type="image/jpeg")


@router.post("/cameras/discover")
async def discover(disc=Depends(get_discovery)):
    await run_in_threadpool(disc.discover)
    return [
        {
            "id": c.id,
            "position": c.position,
            "available": c.available,
            "ip": c.ip,
            "state": c.health.state if c.health else "offline",
        }
        for c in disc.all_cameras
    ]


@router.post("/cameras/watch")
def watch(monitor=Depends(get_camera_monitor)):
    """Asked again every few seconds by a page that shows the cameras; the streams stop when nobody asks."""
    return monitor.watch()
