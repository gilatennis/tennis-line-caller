from linecaller.core import court
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from .. import settings, store, takes
from ..config import Paths
from ..deps import get_paths, get_run_manager, get_session
from ..runs import RunManager, run_active

router = APIRouter()


class SettingsUpdate(BaseModel):
    take: str | None = None
    mode: str | None = None


@router.get("/settings")
def get_settings(s: Session = Depends(get_session), paths: Paths = Depends(get_paths)):
    return settings.view(s, paths)


@router.put("/settings")
def put_settings(body: SettingsUpdate, request: Request, s: Session = Depends(get_session),
                 paths: Paths = Depends(get_paths), rm: RunManager = Depends(get_run_manager)):
    if run_active(rm):
        raise HTTPException(409, "settings are locked during a run")
    if body.mode is not None and body.mode not in court.MODES:
        raise HTTPException(422, f"bad mode {body.mode!r}, expected one of {list(court.MODES)}")
    mode = body.mode
    if body.take is not None:
        try:
            takes.resolve(paths, body.take)
        except takes.TakeNotFound:
            raise HTTPException(404, f"{body.take}: take not found")
        if mode is None:
            mode = settings.take_mode(paths, body.take)  # None for an unreadable take.json: keep the stored mode
        store.set_setting(s, "take", body.take)
    if mode is not None:
        store.set_setting(s, "mode", mode)
    view = settings.view(s, paths)
    # tell every open tab (sync route: runs off the event loop, so hand over thread-safely)
    request.app.state.broadcaster.publish_threadsafe({"type": "settings", **view})
    return view
