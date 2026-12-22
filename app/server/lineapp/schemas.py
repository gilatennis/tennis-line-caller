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
    half: str | None = None
    live: "LiveSummary | None" = None


class ProgressMessage(BaseModel):
    type: Literal["progress"] = "progress"
    frame: int
    n_frames: int
    live: "LiveSummary | None" = None


class LiveSummary(BaseModel):
    frames: int
    cameras: list[int]
    searched_fps: float
    lag_s: float | None
    clock_off: list[int] = []  # cameras whose Pi clock is off: their frames are left out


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


class SettingsMessage(BaseModel):
    """Sent after PUT /api/settings so every open tab shows the same take and mode; same body as GET."""

    type: Literal["settings"] = "settings"
    take: str | None
    mode: str | None
    take_mode: str | None
