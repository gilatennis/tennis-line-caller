import asyncio
import json
import threading
import time

import pandas as pd
import pytest
from conftest import TAKE_ID
from lineapp import store
from lineapp.broadcaster import Broadcaster
from lineapp.db import make_engine, migrate, session_factory
from lineapp.runs import RunBusy, RunManager
from lineapp.schemas import CallMessage, ProgressMessage, RunStateMessage

from linecaller.calls import replay_session
from linecaller.tools import replay_take


@pytest.fixture
def loop():
    """An asyncio loop running in a background thread, as uvicorn's would."""
    lp = asyncio.new_event_loop()
    t = threading.Thread(target=lp.run_forever, daemon=True)
    t.start()
    yield lp
    lp.call_soon_threadsafe(lp.stop)
    t.join(5)
    lp.close()


def on_loop(loop, fn, *args):
    async def call():
        return fn(*args)

    return asyncio.run_coroutine_threadsafe(call(), loop).result(5)


def flush(loop):
    """Wait until the loop has run every callback handed over so far."""
    on_loop(loop, lambda: None)


@pytest.fixture
def sf(paths):
    migrate(paths.db)
    engine = make_engine(paths.db)
    yield session_factory(engine)
    engine.dispose()


@pytest.fixture
def make(paths, sf, loop):
    managers = []

    def build(speed=None, gate=None, cameras=None):
        bc = Broadcaster()
        rm = RunManager(paths, sf, bc, speed, gate=gate, cameras=cameras)
        rm.bind_loop(loop)
        client = on_loop(loop, bc.register)
        managers.append(rm)
        return rm, client

    yield build
    for rm in managers:
        rm.stop()


def messages(loop, client):
    flush(loop)
    out = []
    while client.messages:
        out.append(client.messages.popleft())
    return out


def wait_until(cond, timeout=5.0):
    """Wait for a condition another thread makes true (not a timing assumption)."""
    ev, end = threading.Event(), time.monotonic() + timeout
    while not cond():
        assert time.monotonic() < end, "condition not reached"
        ev.wait(0.005)


def test_run_stores_and_publishes_same_calls_as_replay_take(paths, sf, loop, make):
    rm, client = make()
    run_id = rm.start(TAKE_ID, "singles", "cache")
    rm.wait(5)
    assert rm.state == "idle" and rm.snapshot()["status"] == "done"
    with sf() as s:
        run = store.get_run(s, run_id)
        assert (run.status, run.mode, run.take_mode, run.fps, run.source) == (
            "done",
            "singles",
            "singles",
            30.0,
            "cache",
        )
        stored = [(c.event, c.t_s, c.half, c.call, c.signed_distance) for c in store.list_calls(s, run_id)]

    take = paths.recordings / TAKE_ID
    replay_take.run(take, paths.calibration / "2026-01-01", mode="singles", quiet=True)
    ref = pd.read_csv(take / "analysis" / "replay" / "calls.csv")
    expected = [(int(r.event), r.t / 30.0, r.half, r.call, r.signed_distance) for r in ref.itertuples()]
    assert len(expected) > 0
    assert [s[0] for s in stored] == [e[0] for e in expected]
    for got, exp in zip(stored, expected):
        assert got[2:4] == exp[2:4]
        assert got[1] == pytest.approx(exp[1], abs=1e-9)
        assert got[4] == pytest.approx(exp[4], abs=1e-9)

    msgs = messages(loop, client)
    calls = [CallMessage(**m) for m in msgs if m["type"] == "call"]
    assert [(c.run_id, c.event, c.half, c.call) for c in calls] == [(run_id, e[0], e[2], e[3]) for e in stored]
    states = [RunStateMessage(**m) for m in msgs if m["type"] == "run_state"]
    assert [(s.state, s.status) for s in states] == [("running", "running"), ("idle", "done")]
    assert states[-1].run_id == run_id and states[-1].take == TAKE_ID and states[-1].error is None
    for m in msgs:
        if m["type"] == "progress":
            ProgressMessage(**m)


def test_second_start_raises_busy(make):
    gate = (5, threading.Event())
    rm, _ = make(gate=gate)
    rm.start(TAKE_ID, "singles", "cache")
    with pytest.raises(RunBusy):
        rm.start(TAKE_ID, "singles", "cache")
    gate[1].set()
    rm.wait(5)
    assert rm.state == "idle"


def test_idle_holds_off_starts_and_refuses_while_running(make):
    """Deleting a take works inside idle(): no replay can start until it is done."""
    gate = (5, threading.Event())
    rm, _ = make(gate=gate)
    with rm.idle():
        with pytest.raises(RunBusy):
            rm.start(TAKE_ID, "singles", "cache")
    rm.start(TAKE_ID, "singles", "cache")
    with pytest.raises(RunBusy):
        with rm.idle():
            pass
    gate[1].set()
    rm.wait(5)


def test_stop_ends_run_as_stopped(sf, make):
    gate = (5, threading.Event())
    rm, _ = make(speed=1.0, gate=gate)
    run_id = rm.start(TAKE_ID, "singles", "cache")
    wait_until(lambda: rm.snapshot()["frame"] == 5)  # the worker is held at the gate
    assert rm.state == "running"
    gate[1].set()
    t0 = time.monotonic()
    rm.stop()
    assert time.monotonic() - t0 < 1.0
    assert rm.state == "idle" and rm.snapshot()["status"] == "stopped"
    with sf() as s:
        run = store.get_run(s, run_id)
        assert run.status == "stopped" and run.ended_at is not None


def test_missing_detections_raises_before_thread(paths, sf, make):
    (paths.recordings / TAKE_ID / "analysis" / "detections.csv").unlink()
    rm, _ = make()
    with pytest.raises(FileNotFoundError, match="detections.csv"):
        rm.start(TAKE_ID, "singles", "cache")
    assert rm.state == "idle" and rm.current_run_id is None and rm.snapshot()["status"] is None
    with sf() as s:
        assert store.list_runs(s) == []


def test_worker_exception_sets_error_and_allows_restart(sf, loop, make, monkeypatch):
    def boom(self):
        raise RuntimeError("boom")

    monkeypatch.setattr(replay_session.ReplaySession, "steps", boom)
    rm, client = make()
    run_id = rm.start(TAKE_ID, "singles", "cache")
    rm.wait(5)
    assert rm.state == "error" and rm.error == "boom"
    with sf() as s:
        run = store.get_run(s, run_id)
        assert (run.status, run.error) == ("error", "boom")
    last = [m for m in messages(loop, client) if m["type"] == "run_state"][-1]
    assert (last["state"], last["status"], last["error"], last["run_id"]) == ("error", "error", "boom", run_id)

    monkeypatch.undo()
    run2 = rm.start(TAKE_ID, "singles", "cache")
    assert run2 != run_id and rm.error is None and rm.snapshot()["status"] == "running"
    rm.wait(5)
    assert rm.state == "idle"
    with sf() as s:
        assert store.get_run(s, run2).status == "done"


def test_detect_run_is_not_paced(paths, sf, make, monkeypatch):
    """source=detect runs as fast as the GPU allows, whatever the manager's speed. The detector
    is stubbed with the cached detections; at speed 1e-6 a paced run would never finish."""
    monkeypatch.setattr(replay_session, "detect_frames", replay_session.cache_frames)
    rm, _ = make(speed=1e-6)
    run_id = rm.start(TAKE_ID, "singles", "detect")
    rm.wait(5)
    assert rm.state == "idle" and rm.snapshot()["status"] == "done"
    with sf() as s:
        run = store.get_run(s, run_id)
        assert (run.status, run.source) == ("done", "detect")
        assert len(store.list_calls(s, run_id)) > 0


def test_thread_start_failure_does_not_wedge_later_starts(sf, make, monkeypatch):
    real_start = threading.Thread.start
    failed = []

    def start_once_fails(self):
        if self.name.startswith("run-") and not failed:
            failed.append(self.name)
            raise RuntimeError("can't start new thread")
        return real_start(self)

    monkeypatch.setattr(threading.Thread, "start", start_once_fails)
    rm, _ = make()
    with pytest.raises(RuntimeError, match="can't start new thread"):
        rm.start(TAKE_ID, "singles", "cache")
    assert rm.state == "error" and rm.snapshot()["status"] == "error"
    rm.stop()  # must not join the never-started thread either

    run2 = rm.start(TAKE_ID, "singles", "cache")
    rm.wait(5)
    assert rm.state == "idle"
    with sf() as s:
        assert store.get_run(s, run2).status == "done"


def test_thread_start_failure_with_finish_run_failure_still_sets_error(sf, make, monkeypatch):
    def no_start(self):
        raise RuntimeError("can't start new thread")

    def bad_finish(*a, **kw):
        raise OSError("db gone")

    monkeypatch.setattr(threading.Thread, "start", no_start)
    monkeypatch.setattr(store, "finish_run", bad_finish)
    rm, _ = make()
    with pytest.raises(RuntimeError, match="can't start new thread"):
        rm.start(TAKE_ID, "singles", "cache")
    assert rm.state == "error" and rm.error == "can't start new thread"


# --- live calling -------------------------------------------------------------------------------


class FakeLink:
    """CameraLink's face: open/cameras/batches/previews/close, fed from the fixture detections."""

    def __init__(self, cams, groups, hold=None, open_error=None):
        self.cams, self.groups, self.hold = cams, groups, hold
        self.open_error = open_error
        self.opened = self.closed = False
        self.clock_off = {c: False for c in cams}

    @property
    def cameras(self):
        return list(self.cams)

    def open(self):
        self.opened = True
        if self.open_error is not None:  # failed part way: something may already be running
            raise self.open_error

    def close(self):
        self.closed = True

    def batches(self, stop):
        for g in self.groups:
            if stop.is_set():
                return
            yield [g]
        while self.hold is not None and not stop.is_set():  # a live source never ends by itself
            stop.wait(0.005)

    def previews(self, fps=30.0):
        link = self

        class P:
            def frame(self, f):
                return {}

            def close(self):
                link.close()

        return P()


def live_groups():
    from types import SimpleNamespace

    from linecaller.testing import fast_rally_dets

    d = fast_rally_dets()
    d = d[d.kind == "det"]
    n = int(d.frame.max()) + 1
    return [{c: SimpleNamespace(camera_id=c, data=(c, s // 2), capture_ns=None) for c in (0, 1)} for s in range(2 * n + 40)], {
        (int(c), int(f)): [(float(x), float(y), float(p))]
        for c, f, x, y, p in d[["camera_id", "frame", "cx", "cy", "conf"]].itertuples(index=False)
    }


def make_live(make, link, **kw):
    rm, client = make(**kw)
    groups, by = live_groups()
    link.groups = groups
    rm.set_live_parts(link_factory=lambda cams: link,
                      detector_factory=lambda: (lambda images: [by.get(k, []) for k in images]))
    return rm, client


def test_live_run_publishes_calls_and_closes_the_link(sf, loop, make):
    link = FakeLink([0, 1, 2], [])
    rm, client = make_live(make, link)
    run_id = rm.start_live(TAKE_ID, "singles", "near")
    rm.wait(5)
    assert link.opened and link.closed
    with sf() as s:
        run = store.get_run(s, run_id)
        assert (run.source, run.fps, run.status) == ("live", 30.0, "done")
        assert [c.call for c in store.list_calls(s, run_id)] == ["IN", "OUT"]
    states = [RunStateMessage(**m) for m in messages(loop, client) if m["type"] == "run_state"]
    assert states[0].source == "live" and states[0].half == "near"


def test_live_run_saves_its_log(sf, make, paths):
    link = FakeLink([0, 1, 2], [])
    rm, _ = make_live(make, link)
    run_id = rm.start_live(TAKE_ID, "singles", "near")
    rm.wait(5)
    folder = paths.live_runs / str(run_id)
    assert json.loads((folder / "run.json").read_text())["half"] == "near"
    calls = pd.read_csv(folder / "calls.csv")
    assert calls.call.tolist() == ["IN", "OUT"]
    assert len(pd.read_csv(folder / "frames.csv")) > 0


def test_live_run_stopped_mid_rally_logs_the_calls_made_after_stop(sf, make, paths):
    """calls.csv holds everything the engine produced: the finish's call is logged though never announced."""
    from linecaller.tools.check_fake_live import _read_exact, read_frames, replay_calls, _saved_frames
    from linecaller.core import schema

    link = FakeLink([0, 1, 2], [], hold=True)
    rm, _ = make_live(make, link)
    link.groups = link.groups[: 2 * 110]  # frames 0..109: the second bounce is still open (finish calls it)
    run_id = rm.start_live(TAKE_ID, "singles", "near")
    wait_until(lambda: rm.snapshot()["live"]["frames"] >= 110)
    with sf() as s:
        wait_until(lambda: len(store.list_calls(s, run_id)) == 1)
    rm.stop()
    with sf() as s:
        assert [c.call for c in store.list_calls(s, run_id)] == ["IN"]
    folder = paths.live_runs / str(run_id)
    logged = pd.read_csv(folder / "calls.csv")
    assert logged.call.tolist() == ["IN", "OUT"]
    meta = json.loads((folder / "run.json").read_text())
    dets = _read_exact(folder / "detections.csv", schema.names(schema.DETECTIONS))
    again = replay_calls(_saved_frames(read_frames(folder / "frames.csv"), dets), meta["calib_dir"], meta["cameras"], "singles")
    assert again.call.tolist() == logged.call.tolist() and again.t.tolist() == logged.t.tolist()


def test_run_log_failure_does_not_stop_live_calling(sf, make, monkeypatch):
    from lineapp import runs

    def boom(self, *a):
        raise OSError("disk full")

    monkeypatch.setattr(runs.RunLog, "frame", boom)
    link = FakeLink([0, 1, 2], [])
    rm, _ = make_live(make, link)
    run_id = rm.start_live(TAKE_ID, "singles", "near")
    rm.wait(5)
    with sf() as s:
        assert store.get_run(s, run_id).status == "done"
        assert [c.call for c in store.list_calls(s, run_id)] == ["IN", "OUT"]


def test_run_log_open_failure_does_not_stop_live_calling(sf, make, monkeypatch):
    from lineapp import runs

    def boom(self, folder):
        raise OSError("read-only disk")

    monkeypatch.setattr(runs.RunLog, "open", boom)
    link = FakeLink([0, 1, 2], [])
    rm, _ = make_live(make, link)
    run_id = rm.start_live(TAKE_ID, "singles", "near")
    rm.wait(5)
    with sf() as s:
        assert store.get_run(s, run_id).status == "done"
        assert [c.call for c in store.list_calls(s, run_id)] == ["IN", "OUT"]


def test_live_run_stops_on_request(sf, loop, make):
    link = FakeLink([0, 1, 2], [], hold=True)
    rm, _ = make_live(make, link)
    rm.start_live(TAKE_ID, "singles", "near")
    wait_until(lambda: rm.snapshot()["live"]["frames"] > 0)
    rm.stop()
    assert rm.snapshot()["status"] == "stopped" and link.closed


def test_live_summary_names_cameras_whose_clock_is_off(make):
    link = FakeLink([0, 1, 2], [], hold=True)
    rm, _ = make_live(make, link)
    rm.start_live(TAKE_ID, "singles", "near")
    assert rm.snapshot()["live"]["clock_off"] == []
    link.clock_off[1] = True
    assert rm.snapshot()["live"]["clock_off"] == [1]
    rm.stop()


def test_live_refuses_a_half_without_two_calibrated_cameras(make):
    link = FakeLink([3, 4, 5], [])
    rm, _ = make_live(make, link)
    with pytest.raises(ValueError, match="far half needs calibrating"):
        rm.start_live(TAKE_ID, "singles", "far")
    assert not link.opened and rm.state == "idle"


def test_live_closes_the_link_when_the_start_fails(make, monkeypatch):
    link = FakeLink([0, 1, 2], [])
    rm, _ = make_live(make, link)
    monkeypatch.setattr(store, "create_run", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("db down")))
    with pytest.raises(RuntimeError, match="db down"):
        rm.start_live(TAKE_ID, "singles", "near")
    assert link.opened and link.closed


def test_live_closes_the_link_when_opening_it_fails(make):
    link = FakeLink([0, 1, 2], [], open_error=RuntimeError("controller failed"))
    rm, _ = make_live(make, link)
    with pytest.raises(RuntimeError, match="controller failed"):
        rm.start_live(TAKE_ID, "singles", "near")
    assert link.closed and rm.state == "idle"


def test_replay_and_live_share_one_slot(make):
    link = FakeLink([0, 1, 2], [], hold=True)
    rm, _ = make_live(make, link)
    rm.start_live(TAKE_ID, "singles", "near")
    with pytest.raises(RunBusy):
        rm.start(TAKE_ID, "singles", "cache")
    rm.stop()


def test_live_with_a_bad_take_file_never_opens_the_cameras(make, paths):
    link = FakeLink([0, 1, 2], [])
    rm, _ = make_live(make, link)
    (paths.recordings / TAKE_ID / "take.json").write_text("{bad")
    with pytest.raises(ValueError):
        rm.start_live(TAKE_ID, "singles", "near")
    assert not link.opened and rm.state == "idle"


def test_live_leaves_out_a_camera_moved_during_the_take(make, paths):
    (paths.recordings / TAKE_ID / "take.json").write_text('{"camera_moves": {"0": 50}}')
    link = FakeLink([1, 2], [])
    rm, _ = make_live(make, link)
    with pytest.raises(ValueError, match="1 of 3 cameras done; camera 0 was moved"):  # the fixture calibrates 0 and 1
        rm.start_live(TAKE_ID, "singles", "near")
    assert not link.opened


@pytest.mark.parametrize("cams, off, why", [([0], [], "Not answering: camera 1"), ([0, 1], [1], "Clock off: camera 1")])
def test_live_needs_two_ready_cameras(make, cams, off, why):
    link = FakeLink(cams, [])
    link.clock_off = {c: c in off for c in cams}
    rm, _ = make_live(make, link)
    with pytest.raises(RuntimeError, match=why):
        rm.start_live(TAKE_ID, "singles", "near")
    assert link.closed and rm.state == "idle"


def test_run_is_active_while_live_calling_starts(make):
    from lineapp.runs import run_active

    link = FakeLink([0, 1], [], hold=True)
    rm, _ = make_live(make, link)
    seen = []
    rm.set_live_parts(detector_factory=lambda: seen.append(run_active(rm)) or (lambda ims: [[] for _ in ims]))
    assert not run_active(rm)
    rm.start_live(TAKE_ID, "singles", "near")
    assert seen == [True]
    rm.stop()
    assert not run_active(rm)


def test_a_failing_camera_shutdown_still_ends_the_run(sf, make):
    link = FakeLink([0, 1], [], hold=True)
    rm, _ = make_live(make, link)

    def broken():
        raise OSError("teardown failed")

    link.close = broken
    run_id = rm.start_live(TAKE_ID, "singles", "near")
    rm.stop()
    assert rm.state == "idle"
    with sf() as s:
        assert store.get_run(s, run_id).status == "stopped"


class Cameras:
    """CameraMonitor's face for a run."""

    def __init__(self):
        self.log = []

    def hold(self):
        self.log.append("hold")

    def release(self):
        self.log.append("release")


def test_a_run_holds_the_idle_streams_until_it_ends(make):
    cams, link = Cameras(), FakeLink([0, 1, 2], [], hold=True)
    rm, _ = make_live(make, link, cameras=cams)
    link.open = lambda: cams.log.append("open")
    rm.start_live(TAKE_ID, "singles", "near")
    assert cams.log == ["hold", "open"]
    with pytest.raises(RunBusy):
        rm.start_live(TAKE_ID, "singles", "near")
    assert cams.log == ["hold", "open"]
    rm.stop()
    assert cams.log == ["hold", "open", "release"]


def test_a_failed_start_gives_the_cameras_back_once(make, monkeypatch):
    cams = Cameras()
    rm, _ = make_live(make, FakeLink([0, 1, 2], [], open_error=RuntimeError("no camera")), cameras=cams)
    with pytest.raises(RuntimeError):
        rm.start_live(TAKE_ID, "singles", "near")
    assert cams.log == ["hold", "release"]
    with pytest.raises(ValueError):
        rm.start_live(TAKE_ID, "singles", "far")  # not calibrated
    assert cams.log == ["hold", "release"] * 2
