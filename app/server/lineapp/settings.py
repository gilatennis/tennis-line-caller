"""Operator settings (selected take, singles/doubles), stored in SQLite; take.json is never written."""

from sqlalchemy.orm import Session

from linecaller.core import match_settings

from . import store, takes
from .config import Paths

DEFAULT_MODE = "singles"


def take_mode(paths: Paths, take: str | None) -> str | None:
    """The selected take's take.json mode, or None if no take / it can't be resolved or read."""
    if not take:
        return None
    try:
        return match_settings.load_mode(takes.resolve(paths, take))
    except (takes.TakeNotFound, ValueError):
        return None


def effective_mode(s: Session, paths: Paths) -> str:
    """The stored mode, else the selected take's own mode, else singles."""
    return store.get_setting(s, "mode") or take_mode(paths, store.get_setting(s, "take")) or DEFAULT_MODE


def view(s: Session, paths: Paths) -> dict:
    take = store.get_setting(s, "take")
    return {"take": take, "mode": effective_mode(s, paths), "take_mode": take_mode(paths, take)}


def publish(request, s, paths) -> dict:
    """Tell every open tab the current settings; returns them. Safe from sync routes (thread-safe hand-over)."""
    v = view(s, paths)
    request.app.state.broadcaster.publish_threadsafe({"type": "settings", **v})
    return v
