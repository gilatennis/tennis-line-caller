import json

from conftest import TAKE_ID
from fastapi.testclient import TestClient
from lineapp.main import create_app
from test_runs_api import select


def other_take(paths, mode):
    d = paths.recordings / "2026-02-01/09-00-00"
    d.mkdir(parents=True)
    (d / "take.json").write_text(json.dumps({"mode": mode}))
    return "2026-02-01/09-00-00"


def test_settings_default_mode_singles(client):
    assert client.get("/api/settings").json() == {"take": None, "mode": "singles", "take_mode": None}


def test_settings_reports_take_mode(client, paths):
    (paths.recordings / TAKE_ID / "take.json").write_text(json.dumps({"mode": "doubles"}))
    select(client, mode=None)
    assert client.get("/api/settings").json() == {"take": TAKE_ID, "mode": "doubles", "take_mode": "doubles"}


def test_selecting_take_takes_mode_from_take_json(client, paths):
    t = other_take(paths, "doubles")
    r = client.put("/api/settings", json={"take": t})
    assert r.status_code == 200
    assert r.json() == {"take": t, "mode": "doubles", "take_mode": "doubles"}
    # changing to a singles take resets it, even though a mode was already stored
    r = client.put("/api/settings", json={"take": TAKE_ID})
    assert r.json()["mode"] == "singles"


def test_explicit_mode_overrides(client, paths):
    t = other_take(paths, "doubles")
    r = client.put("/api/settings", json={"take": t, "mode": "singles"})
    assert r.json() == {"take": t, "mode": "singles", "take_mode": "doubles"}
    r = client.put("/api/settings", json={"mode": "doubles"})
    assert r.json()["mode"] == "doubles" and r.json()["take"] == t


def test_bad_inputs(client):
    assert client.put("/api/settings", json={"take": "2030-01-01/00-00-00"}).status_code == 404
    assert client.put("/api/settings", json={"take": "../x"}).status_code == 404
    assert client.put("/api/settings", json={"mode": "triples"}).status_code == 422
    assert client.get("/api/settings").json()["take"] is None


def test_settings_locked_during_run_409(paths):
    import threading

    gate = threading.Event()
    with TestClient(create_app(paths, gate=(5, gate))) as c:
        select(c)
        assert c.post("/api/runs", json={"source": "cache"}).status_code == 201
        assert c.put("/api/settings", json={"mode": "doubles"}).status_code == 409
        c.post("/api/runs/current/stop")
        assert c.put("/api/settings", json={"mode": "doubles"}).status_code == 200


def test_settings_never_writes_take_json(client, paths):
    p = paths.recordings / TAKE_ID / "take.json"
    before = p.read_bytes()
    client.put("/api/settings", json={"take": TAKE_ID, "mode": "doubles"})
    client.put("/api/settings", json={"take": TAKE_ID})
    assert p.read_bytes() == before


def test_run_uses_settings_mode_default(client, paths):
    (paths.recordings / TAKE_ID / "take.json").write_text(json.dumps({"mode": "doubles"}))
    client.put("/api/settings", json={"take": TAKE_ID})
    rid = client.post("/api/runs", json={"source": "cache"}).json()["run_id"]
    client.app.state.run_manager.wait(10)
    assert client.get(f"/api/runs/{rid}").json()["mode"] == "doubles"


def test_null_closes_the_take_and_a_restart_too(client, paths):
    client.put("/api/settings", json={"take": TAKE_ID})
    client.put("/api/settings", json={"mode": "doubles"})
    assert client.get("/api/settings").json()["take"] == TAKE_ID  # not mentioned: stays open
    assert client.put("/api/settings", json={"take": None}).json()["take"] is None
    client.put("/api/settings", json={"take": TAKE_ID})
    with TestClient(create_app(paths)) as c:
        assert c.get("/api/settings").json()["take"] is None
