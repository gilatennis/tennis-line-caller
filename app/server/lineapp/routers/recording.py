from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..deps import get_recorder
from ..recorder import NotRecording, Recorder

router = APIRouter()


class StartRecording(BaseModel):
    mode: Literal["singles", "doubles"] = "singles"


@router.get("/recording")
def get_recording(rec: Recorder = Depends(get_recorder)):
    return rec.snapshot()


@router.post("/recording", status_code=201)
def start_recording(body: StartRecording, rec: Recorder = Depends(get_recorder)):
    try:
        return rec.start(body.mode)
    except RuntimeError as e:  # no camera, disk full
        raise HTTPException(503, str(e))


@router.post("/recording/stop")
def stop_recording(rec: Recorder = Depends(get_recorder)):
    try:
        return rec.stop()
    except NotRecording as e:
        raise HTTPException(409, str(e))
