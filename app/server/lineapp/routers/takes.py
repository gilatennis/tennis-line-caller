from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from linecaller.live.prepare import lock_take, prepare, video_state

from .. import settings, store, takes
from ..config import Paths
from ..deps import get_paths, get_run_manager, get_session
from ..runs import RunBusy, RunManager

router = APIRouter()


@router.get("/takes")
async def list_takes(paths: Paths = Depends(get_paths)):
    return await run_in_threadpool(takes.list_takes, paths)


@router.delete("/takes/{take_id:path}")
def delete_take(
    take_id: str,
    request: Request,
    s: Session = Depends(get_session),
    paths: Paths = Depends(get_paths),
    rm: RunManager = Depends(get_run_manager),
):
    try:
        with rm.idle():  # no replay of it can start while it is being moved
            if video_state(takes.resolve(paths, take_id)) == "preparing":
                raise HTTPException(409, "the take's video is still being prepared")
            takes.trash(paths, take_id)
    except RunBusy:
        raise HTTPException(409, "a take can't be deleted while a replay is running")
    except FileExistsError as e:
        raise HTTPException(409, str(e))
    if store.get_setting(s, "take") == take_id:
        store.delete_setting(s, "take")
        settings.publish(request, s, paths)
    return {"deleted": take_id}


@router.post("/takes/{take_id:path}/prepare", status_code=202)
def prepare_take(take_id: str, paths: Paths = Depends(get_paths)):
    """Make the videos of a take whose preparation was cut off (e.g. the computer was switched off)."""
    d = takes.resolve(paths, take_id)
    log = lock_take(d) if video_state(d) == "unfinished" else None
    if log is None:
        raise HTTPException(409, "the take needs no preparing, or it is being prepared now")
    prepare(d, log)
    return {"preparing": take_id}
