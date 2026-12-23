from datetime import datetime, timezone
from typing import Literal

import cv2
from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from linecaller.core import calibration
from linecaller.core.calib_session import read_frame
from linecaller.core.calibration import load_calibration
from linecaller.core.court_draw import draw_court_overlay

from .. import settings, store, takes
from ..camera_link import PortsBusy
from ..config import Paths
from ..deps import get_paths, get_run_manager, get_session
from ..runs import RunManager, call_message

router = APIRouter()


class StartRun(BaseModel):
    source: Literal["cache", "detect"]


def _iso(d: datetime | None) -> str | None:
    """The store keeps naive UTC; send it with an explicit +00:00 so browsers show local time."""
    if d is None:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.isoformat(timespec="seconds")


def _row(r) -> dict:
    return {
        "id": r.id,
        "take": r.take,
        "started_at": _iso(r.started_at),
        "ended_at": _iso(r.ended_at),
        "mode": r.mode,
        "take_mode": r.take_mode,
        "source": r.source,
        "status": r.status,
        "n_events": r.n_events,
    }


def _calls(s: Session, run_id: int) -> list[dict]:
    return [call_message(c) for c in store.list_calls(s, run_id)]


def _idle_state(run) -> dict:
    """A snapshot-shaped state for a stored run (nothing is live: after a restart, or once finished)."""
    return {
        "state": "idle",
        "run_id": run.id if run else None,
        "take": run.take if run else None,
        "mode": run.mode if run else None,
        "source": run.source if run else None,
        "frame": 0,
        "n_frames": 0,
        "fps": run.fps if run else None,
        "error": run.error if run else None,
        "status": run.status if run else None,
    }


@router.post("/runs", status_code=201)
def start_run(
    body: StartRun,
    rm: RunManager = Depends(get_run_manager),
    s: Session = Depends(get_session),
    paths: Paths = Depends(get_paths),
):
    take = store.get_setting(s, "take")
    if not take:
        raise HTTPException(422, "no take selected")
    mode = settings.effective_mode(s, paths)
    try:
        return {"run_id": rm.start(take, mode, body.source)}
    except FileNotFoundError as e:
        if "detections.csv" in str(e):
            raise HTTPException(422, f"{take}: no analysis/detections.csv; run process_take.py first")
        raise HTTPException(422, f"{take}: {e}")
    except ValueError as e:  # bad mode, invalid take.json
        raise HTTPException(422, str(e))


class StartLive(BaseModel):
    half: Literal["near", "far"]


@router.post("/live", status_code=201)
def start_live(
    body: StartLive,
    rm: RunManager = Depends(get_run_manager),
    s: Session = Depends(get_session),
    paths: Paths = Depends(get_paths),
):
    """Live calling on one half. Uses the chosen take's day calibration; blocks while the cameras start."""
    take = store.get_setting(s, "take")
    if not take:
        raise HTTPException(422, "Choose a take from today first: live calling uses its calibration")
    mode = settings.effective_mode(s, paths)
    try:
        return {"run_id": rm.start_live(take, mode, body.half)}
    except PortsBusy as e:
        raise HTTPException(409, str(e))
    except ValueError as e:  # half not calibrated, bad mode
        raise HTTPException(422, str(e))
    except RuntimeError as e:  # too few cameras answered with a good clock
        raise HTTPException(503, str(e))


@router.post("/runs/current/stop")
async def stop_run(rm: RunManager = Depends(get_run_manager)):
    if rm.snapshot()["state"] not in ("running", "stopping"):
        raise HTTPException(409, "no run is active")
    await run_in_threadpool(rm.stop)
    return rm.snapshot()


@router.get("/runs/current")
def current_run(rm: RunManager = Depends(get_run_manager), s: Session = Depends(get_session)):
    snap = rm.snapshot()
    if snap["state"] != "idle" and snap["run_id"] is not None:
        return {"state": snap, "calls": _calls(s, snap["run_id"])}
    runs = store.list_runs(s)
    if not runs:
        return {"state": snap, "calls": []}
    return {"state": _idle_state(runs[0]), "calls": _calls(s, runs[0].id)}


@router.get("/runs")
def list_runs(s: Session = Depends(get_session)):
    return [_row(r) for r in store.list_runs(s)]


@router.get("/runs/{run_id}")
def get_run(run_id: int, s: Session = Depends(get_session)):
    run = store.get_run(s, run_id)
    if run is None:
        raise HTTPException(404, "run not found")
    return {**_row(run), "calls": _calls(s, run_id)}


@router.get("/runs/{run_id}/calls/{event}/still")
def call_still(run_id: int, event: int, s: Session = Depends(get_session), paths: Paths = Depends(get_paths)):
    run = store.get_run(s, run_id)
    if run is None:
        raise HTTPException(404, "run not found")
    call = next((c for c in store.list_calls(s, run_id) if c.event == event), None)
    if call is None:
        raise HTTPException(404, "call not found")
    if run.source == "live":  # call.t counts from the live start; the take's video is another moment
        raise HTTPException(404, "a live run has no pictures")
    d = takes.resolve(paths, run.take)
    cal_dir = takes.calib_dir(paths, run.take)
    cams = [int(c) for c in call.cams.split()]
    cam = next((c for c in cams if (cal_dir / f"cam{c}.json").is_file() and takes.video_of(d, c)), None)
    if cam is None:
        raise HTTPException(404, "no calibrated camera video for this call")
    try:
        img, _ = read_frame(d, cam, round(call.t))
    except ValueError as e:
        raise HTTPException(404, str(e))
    cal = load_calibration(cal_dir / f"cam{cam}.json")
    img = draw_court_overlay(img, cal)
    u, v = calibration.court_to_image(cal, [(call.x, call.z)])[0]
    h, w = img.shape[:2]
    if 0 <= u < w and 0 <= v < h:
        cv2.circle(img, (int(round(u)), int(round(v))), 14, (255, 0, 255), 2, cv2.LINE_AA)
    ok, buf = cv2.imencode(".jpg", img)
    if not ok:
        raise HTTPException(500, "jpeg encoding failed")
    return Response(buf.tobytes(), media_type="image/jpeg")
