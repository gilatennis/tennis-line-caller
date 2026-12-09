"""WebSocket JSON messages (server -> browser). The worker builds plain dicts matching these."""
from typing import Literal

from pydantic import BaseModel

RunState = Literal["idle", "running", "stopping", "error"]


class RunStateMessage(BaseModel):
    type: Literal["run_state"] = "run_state"
    state: RunState
    run_id: int | None
    take: str | None
    mode: str | None
    source: str | None
    frame: int
    n_frames: int
    fps: float | None
    status: Literal["running", "done", "stopped", "error"] | None
    error: str | None


class ProgressMessage(BaseModel):
    type: Literal["progress"] = "progress"
    frame: int
    n_frames: int


class CallMessage(BaseModel):
    type: Literal["call"] = "call"
    run_id: int
    event: int
    rally: int
    t_s: float
    half: str
    call: Literal["IN", "OUT"]
    signed_distance: float
    x: float
    z: float
    cams: list[int]
    flags: list[str]
    rejected: str
    delay_s: float
