import threading

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from linecaller.core import calib_session
from linecaller.core import rig as rig_mod

from .. import takes
from ..config import Paths
from ..deps import get_paths, get_run_manager, get_session
from ..runs import RunManager, run_active
from .cameras import _take_dir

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


class SetFrame(BaseModel):
    frame: int


def _session(request: Request, paths: Paths, take: str, take_dir) -> calib_session.CalibSession:
    """One session per calibration dir (clicks are shared by every take of the date)."""
    calib = takes.calib_dir(paths, take)
    with _lock:
        cache = request.app.state.__dict__.setdefault("calib_sessions", {})
        if calib not in cache:
            calib.mkdir(parents=True, exist_ok=True)
            cache[calib] = calib_session.CalibSession(take_dir, calib, rig_mod.load_rig(paths.rig_file).ids)
        return cache[calib]


def _ctx(request, take, s, paths, rm=None):
    if rm is not None and run_active(rm):
        raise HTTPException(409, "calibration is locked during a run")
    take, d = _take_dir(paths, s, take)
    return _session(request, paths, take, d), d


def _call(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except ValueError as e:
        raise HTTPException(422, str(e))


@router.get("/calibration/{cam}")
def get_calibration(
    cam: int,
    request: Request,
    take: str | None = None,
    s: Session = Depends(get_session),
    paths: Paths = Depends(get_paths),
):
    sess, _ = _ctx(request, take, s, paths)
    _call(sess.check_cam, cam)
    return sess.view(cam)


@router.post("/calibration/{cam}/click")
def click(
    cam: int,
    body: Click,
    request: Request,
    take: str | None = None,
    s: Session = Depends(get_session),
    paths: Paths = Depends(get_paths),
    rm: RunManager = Depends(get_run_manager),
):
    sess, _ = _ctx(request, take, s, paths, rm)
    return _call(sess.click, cam, body.kind, body.name, body.u, body.v, body.frame)


@router.post("/calibration/{cam}/delete")
def delete(
    cam: int,
    body: Delete,
    request: Request,
    take: str | None = None,
    s: Session = Depends(get_session),
    paths: Paths = Depends(get_paths),
    rm: RunManager = Depends(get_run_manager),
):
    sess, _ = _ctx(request, take, s, paths, rm)
    return _call(sess.delete, cam, body.kind, body.name, body.index)


@router.post("/calibration/{cam}/frame")
def set_frame(
    cam: int,
    body: SetFrame,
    request: Request,
    take: str | None = None,
    s: Session = Depends(get_session),
    paths: Paths = Depends(get_paths),
    rm: RunManager = Depends(get_run_manager),
):
    sess, _ = _ctx(request, take, s, paths, rm)
    return _call(sess.set_frame, cam, body.frame)


@router.post("/calibration/{cam}/fit")
def fit(
    cam: int,
    request: Request,
    take: str | None = None,
    s: Session = Depends(get_session),
    paths: Paths = Depends(get_paths),
    rm: RunManager = Depends(get_run_manager),
):
    sess, d = _ctx(request, take, s, paths, rm)
    _call(sess.check_cam, cam)
    if takes.video_of(d, cam) is None:  # the picker lists every rig camera, not only those with video
        raise HTTPException(422, f"camera {cam} has no video in {d.relative_to(paths.recordings).as_posix()}")
    return _call(sess.fit, cam, take_dir=d)


@router.get("/calibration/{cam}/overlay")
def overlay(
    cam: int,
    request: Request,
    take: str | None = None,
    s: Session = Depends(get_session),
    paths: Paths = Depends(get_paths),
):
    sess, _ = _ctx(request, take, s, paths)
    _call(sess.check_cam, cam)
    p = sess.calib / f"overlay_cam{cam}.png"
    if not p.is_file():
        raise HTTPException(404, f"no overlay for camera {cam}")
    return Response(p.read_bytes(), media_type="image/png")
