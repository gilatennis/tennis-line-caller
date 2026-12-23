import json
import time
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient
from lineapp.main import create_app
from lineapp.recorder import KEEP_FREE, Recorder, free_bytes

from linecaller.live.prepare import lock_take, video_state

STREAMING = [{"id": 0, "state": "streaming", "clock_off": False}]


class Monitor:
    def __init__(self):
        self.raw, self.cams, self.frames = None, STREAMING, True

    recording = property(lambda self: self.raw is not None)

    def states(self):
        return self.cams

    def record(self, raw):
        self.raw = raw
        if self.frames:
            (raw / "camera_0_X.h264").write_bytes(b"v" * 1000)

    def finish_record(self):
        self.raw = None
        return {0: NS(frames=5)}

    def watch(self):
        return self.cams

    def hold(self):
        raise AssertionError("a run took the cameras during a recording")

    def close(self):
        pass


@pytest.fixture
def app(paths):
    """The app with a fake monitor, no real alignment, and a settable free disk space."""
    with TestClient(create_app(paths)) as c:
        st = c.app.state
        mon, sent, prepared = Monitor(), [], []
        st.camera_monitor = st.run_manager._cameras = mon
        disk = NS(free=100e9)
        st.recorder = Recorder(paths, mon, st.run_manager, sent.append, free=lambda: disk.free, tick_s=0.02,
                               prepare=lambda d, log: prepared.append((d, video_state(d))))
        yield NS(c=c, mon=mon, sent=sent, prepared=prepared, disk=disk, rec=st.recorder)


def wait_until(ok):
    end = time.monotonic() + 3
    while not ok():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.005)


def test_record_and_stop(app, paths):
    r = app.c.post("/api/recording", json={"mode": "doubles"})
    assert r.status_code == 201
    take = r.json()["take"]
    d = paths.recordings / take
    assert json.loads((d / "take.json").read_text())["mode"] == "doubles"
    assert app.mon.raw == d / "raw"
    wait_until(lambda: app.sent[-1]["elapsed_s"] > 0)
    assert app.sent[-1]["recording"] and app.sent[-1]["cameras"] == STREAMING
    r = app.c.post("/api/recording/stop").json()
    assert (r["recording"], r["saved"], r["error"]) == (False, take, None)
    assert app.prepared == [(d, "preparing")]  # locked from the recording on: never seen as unfinished
    assert app.c.post("/api/recording/stop").status_code == 409


def test_everything_else_is_locked_while_recording(app, paths):
    take = app.c.post("/api/recording", json={}).json()["take"]
    assert app.c.post("/api/recording", json={}).status_code == 409
    assert app.c.post("/api/live", json={"half": "near"}).status_code == 409
    assert app.c.put("/api/settings", json={"take": "2026-01-01/10-00-00"}).status_code == 409
    assert app.c.post("/api/calibration/0/still").status_code == 409
    assert app.c.delete(f"/api/takes/{take}").status_code == 409
    app.c.post("/api/recording/stop")
    assert app.c.put("/api/settings", json={"take": "2026-01-01/10-00-00"}).status_code == 200


def test_cannot_record_during_a_run(app):
    app.c.app.state.run_manager._state = "running"
    assert app.c.post("/api/recording", json={}).status_code == 409
    app.c.app.state.run_manager._state = "idle"


def test_needs_a_streaming_camera_and_disk_space(app, paths):
    app.mon.cams = [{"id": 0, "state": "missing", "clock_off": False}]
    assert app.c.post("/api/recording", json={}).status_code == 503
    app.mon.cams = STREAMING
    app.disk.free = KEEP_FREE
    assert "disk" in app.c.post("/api/recording", json={}).json()["detail"]
    assert [p.name for p in paths.recordings.iterdir()] == ["2026-01-01"]  # no empty takes left


def test_a_full_disk_or_failed_streams_stop_it_and_keep_the_take(app):
    take = app.c.post("/api/recording", json={}).json()["take"]
    app.disk.free = KEEP_FREE
    wait_until(lambda: not app.rec.snapshot()["recording"])
    assert "disk" in app.rec.snapshot()["error"] and app.rec.snapshot()["saved"] == take
    app.disk.free = 100e9
    wait_until(lambda: time.strftime("%H-%M-%S") != take[-8:])  # takes are named by the second
    app.c.post("/api/recording", json={})
    app.mon.raw = None
    wait_until(lambda: not app.rec.snapshot()["recording"])
    assert "streams failed" in app.rec.snapshot()["error"]
    assert len(app.prepared) == 2


def test_a_recording_without_pictures_leaves_nothing(app, paths):
    app.mon.frames = False
    app.c.post("/api/recording", json={})
    r = app.c.post("/api/recording/stop").json()
    assert "Nothing was recorded" in r["error"] and r["saved"] is None and not app.prepared
    assert not [t for d in paths.recordings.iterdir() for t in d.iterdir() if t.name != "10-00-00"]


def test_closing_the_app_finishes_the_take(app):
    app.c.post("/api/recording", json={})
    app.rec.close()
    assert len(app.prepared) == 1 and not app.mon.recording


def test_unfinished_and_preparing_takes(app, paths, monkeypatch):
    d = Path(paths.recordings / "2026-01-02/09-00-00")
    (d / "raw").mkdir(parents=True)
    (d / "raw" / "camera_0_X.h264").write_bytes(b"v")
    video = lambda: {t["id"]: t["video"] for t in app.c.get("/api/takes").json()}["2026-01-02/09-00-00"]  # noqa: E731
    assert video() == "unfinished"
    log = lock_take(d)
    assert video() == "preparing"
    assert app.c.delete("/api/takes/2026-01-02/09-00-00").status_code == 409
    assert app.c.post("/api/takes/2026-01-02/09-00-00/prepare").status_code == 409
    log.close()
    started = []
    monkeypatch.setattr("lineapp.routers.takes.prepare", lambda d, log: started.append(d))
    assert app.c.post("/api/takes/2026-01-02/09-00-00/prepare").status_code == 202
    assert started == [d]
    (d / "recording_summary.json").write_text("{}")
    assert video() == "ready"
    assert app.c.post("/api/takes/2026-01-02/09-00-00/prepare").status_code == 409


def test_free_space_is_of_the_recordings_disk(tmp_path, monkeypatch):
    (tmp_path / "disk").mkdir()
    asked = []
    monkeypatch.setattr("lineapp.recorder.shutil.disk_usage", lambda p: asked.append(p) or NS(free=1))
    free_bytes(tmp_path / "disk")
    free_bytes(tmp_path / "disk" / "recordings" / "new")
    assert asked == [tmp_path / "disk"] * 2
