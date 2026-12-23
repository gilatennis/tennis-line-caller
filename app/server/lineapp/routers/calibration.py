import threading
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel

from linecaller.core import calib_session
from linecaller.core import rig as rig_mod

from ..config import Paths
from ..deps import get_camera_monitor, get_paths, get_run_manager
from ..runs import RunManager, run_active

router = APIRouter()
_lock = threading.Lock()


class Click(BaseModel):
    kind: str
    name: str
    u: float
    v: float
    frame: int


class Delete(BaseModel):
    kind: str
    name: str
    index: int | None = None


def _session(request: Request, paths: Paths, rm: RunManager | None = None) -> calib_session.CalibSession:
    """Today's calibration, made on pictures from the live cameras. With rm: for an edit, refused during a run."""
    if rm is not None and run_active(rm):
        raise HTTPException(409, "calibration is locked during a run")
    calib = paths.calibration / date.today().isoformat()
    with _lock:
        cache = request.app.state.__dict__.setdefault("calib_sessions", {})
        if calib not in cache:
            cache[calib] = calib_session.CalibSession(None, calib, rig_mod.load_rig(paths.rig_file).ids)
        return cache[calib]


def _clicked(request: Request, paths: Paths, rm: RunManager, cam: int) -> calib_session.CalibSession:
    """The session for a click, delete or fit: these need a picture taken today."""
    sess = _session(request, paths, rm)
    _call(sess.check_cam, cam)
    if not calib_session.still_path(sess.calib, cam).is_file():
        raise HTTPException(422, f"take a picture of camera {cam} first")
    return sess


def _call(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except ValueError as e:
        raise HTTPException(422, str(e))


@router.get("/calibration/{cam}")
def get_calibration(
    cam: int,
    request: Request,
    paths: Paths = Depends(get_paths),
):
    sess = _session(request, paths)
    _call(sess.check_cam, cam)
    return sess.view(cam)


@router.post("/calibration/{cam}/click")
def click(
    cam: int,
    body: Click,
    request: Request,
    paths: Paths = Depends(get_paths),
    rm: RunManager = Depends(get_run_manager),
):
    sess = _clicked(request, paths, rm, cam)
    return _call(sess.click, cam, body.kind, body.name, body.u, body.v, body.frame)


@router.post("/calibration/{cam}/delete")
def delete(
    cam: int,
    body: Delete,
    request: Request,
    paths: Paths = Depends(get_paths),
    rm: RunManager = Depends(get_run_manager),
):
    sess = _clicked(request, paths, rm, cam)
    return _call(sess.delete, cam, body.kind, body.name, body.index)


@router.post("/calibration/{cam}/still")
def take_still(
    cam: int,
    request: Request,
    paths: Paths = Depends(get_paths),
    rm: RunManager = Depends(get_run_manager),
    monitor=Depends(get_camera_monitor),
):
    """Calibrate on the camera's picture of this moment; clicks on an earlier picture are dropped."""
    sess = _session(request, paths, rm)
    _call(sess.check_cam, cam)
    img = monitor.latest(cam)
    if img is None:
        raise HTTPException(503, f"camera {cam} is not streaming")
    sess.calib.mkdir(parents=True, exist_ok=True)
    return _call(sess.set_still, cam, img)


@router.get("/calibration/{cam}/still")
def still(cam: int, request: Request, paths: Paths = Depends(get_paths)):
    sess = _session(request, paths)
    _call(sess.check_cam, cam)
    p = calib_session.still_path(sess.calib, cam)
    if not p.is_file():
        raise HTTPException(404, f"no picture of camera {cam} today")
    return Response(p.read_bytes(), media_type="image/png")


@router.post("/calibration/{cam}/fit")
def fit(cam: int, request: Request, paths: Paths = Depends(get_paths), rm: RunManager = Depends(get_run_manager)):
    return _call(_clicked(request, paths, rm, cam).fit, cam)


@router.get("/calibration/{cam}/overlay")
def overlay(
    cam: int,
    request: Request,
    paths: Paths = Depends(get_paths),
):
    sess = _session(request, paths)
    _call(sess.check_cam, cam)
    p = sess.calib / f"overlay_cam{cam}.png"
    if not p.is_file():
        raise HTTPException(404, f"no overlay for camera {cam}")
    return Response(p.read_bytes(), media_type="image/png")
