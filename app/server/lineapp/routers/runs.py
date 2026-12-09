from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from sqlalchemy.orm import Session

from .. import store, takes
from ..config import Paths
from ..deps import get_paths, get_run_manager, get_session
from ..runs import RunBusy, RunManager, call_message

router = APIRouter()


class StartRun(BaseModel):
    source: Literal["cache", "detect"]


def _iso(d: datetime | None) -> str | None:
    return d.isoformat() if d else None


def _row(r) -> dict:
    return {"id": r.id, "take": r.take, "started_at": _iso(r.started_at), "ended_at": _iso(r.ended_at),
            "mode": r.mode, "source": r.source, "status": r.status, "n_events": r.n_events}


def _calls(s: Session, run_id: int) -> list[dict]:
    return [call_message(c) for c in store.list_calls(s, run_id)]


def _idle_state(run) -> dict:
    """A snapshot-shaped state for a stored run (nothing is live: after a restart, or once finished)."""
    return {"state": "idle", "run_id": run.id if run else None, "take": run.take if run else None,
            "mode": run.mode if run else None, "source": run.source if run else None, "frame": 0, "n_frames": 0,
            "fps": run.fps if run else None, "error": run.error if run else None,
            "status": run.status if run else None}


@router.post("/runs", status_code=201)
def start_run(body: StartRun, rm: RunManager = Depends(get_run_manager), s: Session = Depends(get_session),
              paths: Paths = Depends(get_paths)):
    take = store.get_setting(s, "take")
    if not take:
        raise HTTPException(422, "no take selected")
    mode = store.get_setting(s, "mode")  # None: the take's own mode
    try:
        return {"run_id": rm.start(take, mode, body.source)}
    except RunBusy as e:
        raise HTTPException(409, str(e))
    except takes.TakeNotFound:
        raise HTTPException(404, f"{take}: take not found")
    except FileNotFoundError as e:
        if "detections.csv" in str(e):
            raise HTTPException(422, f"{take}: no analysis/detections.csv; run process_take.py first")
        raise HTTPException(422, f"{take}: {e}")
    except ValueError as e:  # bad mode, invalid take.json
        raise HTTPException(422, str(e))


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
