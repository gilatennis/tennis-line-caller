"""App-wide exception handlers: domain errors map to one status code and message."""

from fastapi.testclient import TestClient
from lineapp import takes
from lineapp.main import create_app
from lineapp.runs import RunBusy


def _client(paths):
    app = create_app(paths)

    @app.get("/_test/take")
    def missing_take():
        raise takes.TakeNotFound("2026-01-01/00-00-00")

    @app.get("/_test/busy")
    def busy():
        raise RunBusy("a run is running")

    return TestClient(app, raise_server_exceptions=False)


def test_take_not_found_is_404(paths):
    with _client(paths) as c:
        r = c.get("/_test/take")
    assert r.status_code == 404
    assert r.json() == {"detail": "2026-01-01/00-00-00: take not found"}


def test_run_busy_is_409(paths):
    with _client(paths) as c:
        r = c.get("/_test/busy")
    assert r.status_code == 409
    assert r.json() == {"detail": "a run is running"}
