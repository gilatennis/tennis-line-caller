from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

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
            takes.trash(paths, take_id)
    except RunBusy:
        raise HTTPException(409, "a take can't be deleted while a replay is running")
    except FileExistsError as e:
        raise HTTPException(409, str(e))
    if store.get_setting(s, "take") == take_id:
        store.delete_setting(s, "take")
        settings.publish(request, s, paths)
    return {"deleted": take_id}
