"""Dependency providers (re-exported by main.py); tests override them via app.dependency_overrides."""

from collections.abc import Iterator

from fastapi import Request
from sqlalchemy.orm import Session
from starlette.requests import HTTPConnection

from .config import Paths
from .runs import RunManager


def get_paths(conn: HTTPConnection) -> Paths:
    return conn.app.state.paths


def get_run_manager(conn: HTTPConnection) -> RunManager:
    return conn.app.state.run_manager


def get_session(request: Request) -> Iterator[Session]:
    with request.app.state.session_factory() as s:
        yield s


def get_camera_monitor(conn: HTTPConnection):
    return conn.app.state.camera_monitor


def get_recorder(conn: HTTPConnection):
    return conn.app.state.recorder


def get_discovery(conn: HTTPConnection):
    """A CameraDiscovery for the rig file, built per request (construction does IO); tests override this."""
    from linecaller.live.camera_discovery import CameraDiscovery

    return CameraDiscovery(str(conn.app.state.paths.rig_file), claim_clock=False)
