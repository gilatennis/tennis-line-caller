from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .config import Paths
from .routers import health


def create_app(paths: Paths, speed: float | None = 1.0) -> FastAPI:
    """speed goes to the RunManager (later task); None means unpaced."""
    app = FastAPI(title="Line caller operator app")
    app.state.paths = paths
    app.state.speed = speed
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173"], allow_methods=["*"],
                       allow_headers=["*"])
    app.include_router(health.router, prefix="/api")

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
