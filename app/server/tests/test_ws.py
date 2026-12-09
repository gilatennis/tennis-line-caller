import threading

from fastapi.testclient import TestClient

from conftest import TAKE_ID
from lineapp import store
from lineapp.main import create_app


def read_json(ws):
    """Next JSON message, skipping binary previews."""
    while True:
        m = ws.receive()
        if m.get("text") is not None:
            import json
            return json.loads(m["text"])


def test_ws_receives_state_and_calls(paths):
    gate = (0, threading.Event())  # hold at frame 0 so the socket is attached before any call
    with TestClient(create_app(paths, speed=None, gate=gate)) as c:
        with c.websocket_connect("/ws") as ws:
            first = read_json(ws)
            assert first["type"] == "run_state" and first["state"] == "idle" and first["run_id"] is None
            with c.app.state.session_factory() as s:
                store.set_setting(s, "take", TAKE_ID)
                store.set_setting(s, "mode", "singles")
            run_id = c.post("/api/runs", json={"source": "cache"}).json()["run_id"]
            gate[1].set()
            calls = []
            while True:
                m = read_json(ws)
                if m["type"] == "call":
                    calls.append(m)
                if m["type"] == "run_state" and m["state"] == "idle":
                    break
            assert len(calls) > 0 and all(m["run_id"] == run_id for m in calls)
            with c.app.state.session_factory() as s:
                stored = store.list_calls(s, run_id)
            assert [m["event"] for m in calls] == [r.event for r in stored]
            assert calls == c.get(f"/api/runs/{run_id}").json()["calls"]


def wait_until(cond):
    ev = threading.Event()
    for _ in range(1000):
        if cond():
            return
        ev.wait(0.005)
    raise AssertionError("condition not reached")


def test_ws_disconnect_unregisters_client(paths):
    with TestClient(create_app(paths, speed=None)) as c:
        bc = c.app.state.broadcaster
        with c.websocket_connect("/ws") as ws:
            read_json(ws)
            assert len(bc._clients) == 1
        wait_until(lambda: not bc._clients)


def test_settings_change_is_broadcast(paths):
    """A second tab learns about a take/mode change made in another tab."""
    from lineapp.schemas import SettingsMessage

    with TestClient(create_app(paths, speed=None)) as c:
        with c.websocket_connect("/ws") as ws:
            assert read_json(ws)["type"] == "run_state"
            body = c.put("/api/settings", json={"take": TAKE_ID, "mode": "doubles"}).json()
            m = read_json(ws)
            assert m == {"type": "settings", **body} == {"type": "settings", **c.get("/api/settings").json()}
            assert (m["take"], m["mode"]) == (TAKE_ID, "doubles")
            SettingsMessage(**m)
