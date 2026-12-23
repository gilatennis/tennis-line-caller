import asyncio
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse

from . import store
from .broadcaster import Broadcaster
from .camera_monitor import CameraMonitor
from .config import Paths
from .db import make_engine, migrate, session_factory
from .deps import (  # noqa: F401  (re-exported providers)
    get_camera_monitor,
    get_discovery,
    get_paths,
    get_recorder,
    get_run_manager,
    get_session,
)
from .recorder import Recorder
from .routers import calibration, cameras, health, recording, runs, settings, takes, ws
from .runs import RunBusy, RunManager
from .takes import TakeNotFound


def create_app(paths: Paths, speed: float | None = 1.0, gate: tuple[int, threading.Event] | None = None) -> FastAPI:
    """speed goes to the RunManager; None means unpaced. `gate` is for tests only: the worker
    waits on the event after frame gate[0] (stop() releases it)."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        migrate(paths.db)
        app.state.engine = make_engine(paths.db)
        app.state.session_factory = session_factory(app.state.engine)
        app.state.camera_monitor = CameraMonitor(paths.rig_file, app.state.broadcaster.publish_preview_threadsafe)
        app.state.run_manager = RunManager(
            paths, app.state.session_factory, app.state.broadcaster, speed, gate=gate, cameras=app.state.camera_monitor
        )
        app.state.recorder = Recorder(
            paths, app.state.camera_monitor, app.state.run_manager, app.state.broadcaster.publish_threadsafe
        )
        with app.state.session_factory() as s:
            store.mark_interrupted(s)
            store.delete_setting(s, "take")  # the app opens on the cameras, not on the last take
        app.state.run_manager.bind_loop(asyncio.get_running_loop())
        try:
            yield
        finally:
            try:
                await run_in_threadpool(app.state.recorder.close)
                await run_in_threadpool(app.state.run_manager.stop)
                await run_in_threadpool(app.state.camera_monitor.close)
            finally:
                app.state.engine.dispose()

    app = FastAPI(title="Line caller operator app", lifespan=lifespan)
    app.state.paths = paths
    app.state.speed = speed
    app.state.broadcaster = Broadcaster()

    @app.exception_handler(TakeNotFound)
    def take_not_found(request: Request, exc: TakeNotFound):
        return JSONResponse({"detail": f"{exc}: take not found"}, status_code=404)

    @app.exception_handler(RunBusy)
    def run_busy(request: Request, exc: RunBusy):
        return JSONResponse({"detail": str(exc)}, status_code=409)

    app.add_middleware(
        CORSMiddleware, allow_origins=["http://localhost:5173"], allow_methods=["*"], allow_headers=["*"]
    )
    app.include_router(health.router, prefix="/api")
    app.include_router(runs.router, prefix="/api")
    app.include_router(takes.router, prefix="/api")
    app.include_router(settings.router, prefix="/api")
    app.include_router(cameras.router, prefix="/api")
    app.include_router(calibration.router, prefix="/api")
    app.include_router(recording.router, prefix="/api")
    app.include_router(ws.router)

    @app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
    def api_not_found(rest: str):
        raise HTTPException(404, "Not Found")

    if paths.web_dist.is_dir() and (paths.web_dist / "index.html").exists():
        dist = paths.web_dist.resolve()

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            f = (dist / path).resolve()
            if path and f.is_file() and dist in f.parents:
                return FileResponse(f)
            return FileResponse(dist / "index.html")

    return app
