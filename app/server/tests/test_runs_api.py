import shutil
import json
import threading
from datetime import datetime, timedelta

import pytest
from conftest import TAKE_ID
from fastapi.testclient import TestClient
from lineapp import store
from lineapp.main import create_app
from lineapp.runs import call_message


def select(client, take=TAKE_ID, mode="singles"):
    with client.app.state.session_factory() as s:
        if take is not None:
            store.set_setting(s, "take", take)
        if mode is not None:
            store.set_setting(s, "mode", mode)


def wait_until_frame(rm, frame):
    end = threading.Event()
    for _ in range(1000):
        if rm.snapshot()["frame"] == frame:
            return
        end.wait(0.005)
    raise AssertionError("frame not reached")


def wait_idle(client):
    client.app.state.run_manager.wait(5)
    assert client.app.state.run_manager.snapshot()["state"] == "idle"


@pytest.fixture
def unpaced(paths):
    with TestClient(create_app(paths, speed=None)) as c:
        yield c


def test_start_run_then_history_lists_it(unpaced):
    c = unpaced
    select(c)
    r = c.post("/api/runs", json={"source": "cache"})
    assert r.status_code == 201
    run_id = r.json()["run_id"]
    wait_idle(c)
    runs = c.get("/api/runs").json()
    assert len(runs) == 1
    row = runs[0]
    assert set(row) == {"id", "take", "started_at", "ended_at", "mode", "source", "status", "n_events", "take_mode"}
    assert (row["id"], row["take"], row["mode"], row["source"], row["status"]) == (
        run_id,
        TAKE_ID,
        "singles",
        "cache",
        "done",
    )
    assert row["n_events"] > 0 and row["ended_at"] is not None
    assert row["take_mode"] == "singles"
    for ts in (row["started_at"], row["ended_at"]):  # stored as naive UTC; sent with an explicit offset
        assert datetime.fromisoformat(ts).utcoffset() == timedelta(0), ts
    detail = c.get(f"/api/runs/{run_id}").json()
    assert datetime.fromisoformat(detail["started_at"]).utcoffset() == timedelta(0)
    assert detail["id"] == run_id and detail["take_mode"] == "singles" and len(detail["calls"]) == row["n_events"]
    assert [x["event"] for x in detail["calls"]] == sorted(x["event"] for x in detail["calls"])
    assert detail["calls"][0]["type"] == "call" and detail["calls"][0]["run_id"] == run_id
    assert c.get("/api/runs/9999").status_code == 404


def test_start_without_selected_take_422(unpaced):
    assert unpaced.post("/api/runs", json={"source": "cache"}).status_code == 422


def test_bad_source_422(unpaced):
    select(unpaced)
    assert unpaced.post("/api/runs", json={"source": "nope"}).status_code == 422


def test_start_twice_409(paths):
    gate = (5, threading.Event())
    with TestClient(create_app(paths, speed=1.0, gate=gate)) as c:
        select(c)
        assert c.post("/api/runs", json={"source": "cache"}).status_code == 201
        r = c.post("/api/runs", json={"source": "cache"})
        assert r.status_code == 409
        gate[1].set()
        c.app.state.run_manager.wait(5)


def test_start_without_detections_422(unpaced, paths):
    (paths.recordings / TAKE_ID / "analysis" / "detections.csv").unlink()
    select(unpaced)
    r = unpaced.post("/api/runs", json={"source": "cache"})
    assert r.status_code == 422
    assert r.json()["detail"] == f"{TAKE_ID}: no analysis/detections.csv; run process_take.py first"
    assert unpaced.get("/api/runs").json() == []


def test_start_excluded_or_malformed_take_404(unpaced, paths):
    select(unpaced, take="../../etc")
    assert unpaced.post("/api/runs", json={"source": "cache"}).status_code == 404
    (paths.recordings / TAKE_ID / "take.json").write_text(json.dumps({"mode": "singles", "excluded": True}))
    select(unpaced)
    assert unpaced.post("/api/runs", json={"source": "cache"}).status_code == 404


def test_stop_when_idle_409(unpaced):
    assert unpaced.post("/api/runs/current/stop").status_code == 409


def test_stop_active_run(paths):
    gate = (5, threading.Event())
    with TestClient(create_app(paths, speed=1.0, gate=gate)) as c:
        select(c)
        run_id = c.post("/api/runs", json={"source": "cache"}).json()["run_id"]
        gate[1].set()
        r = c.post("/api/runs/current/stop")
        assert r.status_code == 200
        assert r.json()["status"] == "stopped" and r.json()["run_id"] == run_id
        assert c.get("/api/runs").json()[0]["status"] == "stopped"


def test_current_returns_calls_so_far_after_reconnect(paths, unpaced):
    # find a frame just after the first call is emitted, using an unpaced reference run
    select(unpaced)
    unpaced.post("/api/runs", json={"source": "cache"})
    wait_idle(unpaced)
    with unpaced.app.state.session_factory() as s:
        calls = store.list_calls(s, 1)
    assert len(calls) >= 2
    first, last = calls[0].emit_frame, calls[-1].emit_frame
    assert first < last
    gate = (first, threading.Event())
    with TestClient(create_app(paths, speed=None, gate=gate)) as c:
        select(c)
        c.post("/api/runs", json={"source": "cache"})
        rm = c.app.state.run_manager
        wait_until_frame(rm, first)
        cur = c.get("/api/runs/current").json()
        assert cur["state"]["state"] == "running" and cur["state"]["status"] == "running"
        assert [x["event"] for x in cur["calls"]] == [r.event for r in calls if r.emit_frame <= first]
        gate[1].set()
        rm.wait(5)


def test_current_when_idle_returns_newest_run(unpaced):
    c = unpaced
    empty = c.get("/api/runs/current").json()
    assert empty["calls"] == [] and empty["state"]["state"] == "idle" and empty["state"]["run_id"] is None
    select(c)
    c.post("/api/runs", json={"source": "cache"})
    wait_idle(c)
    r2 = c.post("/api/runs", json={"source": "cache"}).json()["run_id"]
    wait_idle(c)
    cur = c.get("/api/runs/current").json()
    assert cur["state"]["state"] == "idle" and cur["state"]["run_id"] == r2
    assert cur["state"]["take"] == TAKE_ID and cur["state"]["status"] == "done"
    assert len(cur["calls"]) > 0 and all(x["run_id"] == r2 for x in cur["calls"])


def test_shutdown_stops_active_run(paths):
    gate = (5, threading.Event())
    with TestClient(create_app(paths, speed=1.0, gate=gate)) as c:
        select(c)
        c.post("/api/runs", json={"source": "cache"})
        rm = c.app.state.run_manager
        wait_until_frame(rm, 5)  # held at the gate
        assert rm.snapshot()["state"] == "running"
    from lineapp.db import make_engine, session_factory

    engine = make_engine(paths.db)
    with session_factory(engine)() as s:
        assert [r.status for r in store.list_runs(s)] == ["stopped"]
    engine.dispose()


def test_call_message_nan_is_null():
    class Row:
        run_id, event, rally, t_s, half, call = 1, 0, 0, 1.0, "near", "IN"
        signed_distance, x, z = float("nan"), float("inf"), 1.0
        cams, flags, rejected, delay_s = "0 1", "", "", 0.1

    m = call_message(Row)
    assert m["signed_distance"] is None and m["x"] is None and m["z"] == 1.0
    json.dumps(m, allow_nan=False)


def _run_with_calls(c):
    select(c)
    run_id = c.post("/api/runs", json={"source": "cache"}).json()["run_id"]
    wait_idle(c)
    return run_id, c.get(f"/api/runs/{run_id}").json()["calls"]


def test_call_still_returns_jpeg_with_marker(unpaced):
    import cv2
    import numpy as np

    from linecaller.core import calibration

    run_id, calls = _run_with_calls(unpaced)
    call = next(x for x in calls if x["cams"])
    r = unpaced.get(f"/api/runs/{run_id}/calls/{call['event']}/still")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    img = cv2.imdecode(np.frombuffer(r.content, np.uint8), cv2.IMREAD_COLOR)
    assert img.shape[:2] == (720, 1280)
    cam = call["cams"][0] if isinstance(call["cams"], list) else int(str(call["cams"]).split()[0])
    cal = calibration.load_calibration(unpaced.app.state.paths.calibration / "2026-01-01" / f"cam{cam}.json")
    u, v = calibration.court_to_image(cal, [(call["x"], call["z"])])[0]
    assert 0 <= u < 1280 and 0 <= v < 720
    u, v = int(u), int(v)
    patch = img[max(v - 30, 0) : v + 30, max(u - 30, 0) : u + 30]
    magenta = (patch[..., 0] > 150) & (patch[..., 1] < 100) & (patch[..., 2] > 150)
    assert magenta.sum() > 5


def test_call_still_unknown_event_404(unpaced):
    run_id, _ = _run_with_calls(unpaced)
    assert unpaced.get(f"/api/runs/{run_id}/calls/9999/still").status_code == 404
    assert unpaced.get("/api/runs/9999/calls/0/still").status_code == 404


# --- live calling -------------------------------------------------------------------------------


class _Link:
    def __init__(self, error=None):
        self.error, self.closed = error, False
        self.cameras = [0, 1]
        self.clock_off = {0: False, 1: False}

    def open(self):
        if self.error:
            raise self.error

    def close(self):
        self.closed = True

    def batches(self, stop):
        while not stop.is_set():
            stop.wait(0.005)
        yield from ()

    def previews(self, fps=30.0):
        link = self

        class P:
            def frame(self, f):
                return {}

            def close(self):
                link.close()

        return P()


def live_client(client, link):
    client.app.state.run_manager.set_live_parts(link_factory=lambda cams: link,
                                                detector_factory=lambda: (lambda ims: [[] for _ in ims]))
    return client


def test_live_start_and_stop(client):
    from lineapp.camera_link import PortsBusy  # noqa: F401

    link = _Link()
    live_client(client, link)
    select(client)
    r = client.post("/api/live", json={"half": "near"})
    assert r.status_code == 201
    state = client.get("/api/runs/current").json()["state"]
    assert (state["source"], state["half"], state["state"]) == ("live", "near", "running")
    assert client.post("/api/runs/current/stop").status_code == 200
    assert link.closed


def test_live_errors(client):
    from lineapp.camera_link import PortsBusy

    select(client)
    live_client(client, _Link())
    r = client.post("/api/live", json={"half": "far"})
    assert r.status_code == 422 and "needs calibrating" in r.json()["detail"]
    live_client(client, _Link(PortsBusy("Camera ports [5000] are in use. Quit main.py first.")))
    r = client.post("/api/live", json={"half": "near"})
    assert r.status_code == 409 and "Quit main.py" in r.json()["detail"]
    live_client(client, _Link(RuntimeError("No camera of this half answered. Check the Pis are on.")))
    r = client.post("/api/live", json={"half": "near"})
    assert r.status_code == 503 and "No camera" in r.json()["detail"]
    assert client.post("/api/live", json={"half": "middle"}).status_code == 422


def test_live_can_use_a_given_calibration_day(client, paths):
    new = paths.calibration / "2026-02-02"
    shutil.copytree(paths.calibration / "2026-01-01", new)
    live_client(client, _Link())
    for day, used in ((None, "2026-02-02"), ("2026-01-01", "2026-01-01")):
        assert client.post("/api/live", json={"half": "near", "calib_day": day}).status_code == 201
        assert client.get("/api/runs/current").json()["state"]["take"] == f"{used}/live"
        client.post("/api/runs/current/stop")
    assert client.post("/api/live", json={"half": "near", "calib_day": "../x"}).status_code == 422


def test_live_needs_no_take_and_takes_its_own_mode(client):
    live_client(client, _Link())
    r = client.post("/api/live", json={"half": "near", "mode": "doubles"})
    assert r.status_code == 201
    state = client.get("/api/runs/current").json()["state"]
    assert (state["take"], state["mode"]) == ("2026-01-01/live", "doubles")
    client.post("/api/runs/current/stop")


def test_a_live_run_has_no_stills(client):
    """Its times count from the live start, so the chosen take's video shows another moment."""
    from lineapp import store

    select(client)
    r = client.post("/api/runs", json={"source": "cache"})
    assert r.status_code == 201
    run_id = r.json()["run_id"]
    client.app.state.run_manager.wait(30)
    event = client.get(f"/api/runs/{run_id}").json()["calls"][0]["event"]
    assert client.get(f"/api/runs/{run_id}/calls/{event}/still").status_code == 200
    with client.app.state.run_manager._sf() as s:
        store.get_run(s, run_id).source = "live"
        s.commit()
    r = client.get(f"/api/runs/{run_id}/calls/{event}/still")
    assert r.status_code == 404 and "live" in r.json()["detail"]
