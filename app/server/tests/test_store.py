import sqlalchemy as sa
from lineapp import store
from lineapp.db import make_engine, migrate, session_factory

from linecaller.calls.line_judge import BounceCall


def make_call(event, t=10.0):
    return BounceCall(
        event=event,
        rally=1,
        t=t,
        half="near",
        cams=[0, 1],
        per_cam_xz={},
        x=1.0,
        z=2.0,
        spread=0.1,
        agree_min_spread=0.1,
        agree_offset=0.0,
        signed_distance=-0.05,
        call="IN",
        flags=["a", "b"],
    )


def setup(tmp_path):
    db = tmp_path / "s.db"
    migrate(db)
    engine = make_engine(db)
    return engine, session_factory(engine)


def test_migrate_creates_tables(tmp_path):
    engine, _ = setup(tmp_path)
    assert {"settings", "runs", "calls"} <= set(sa.inspect(engine).get_table_names())


def test_settings_roundtrip(tmp_path):
    _, sf = setup(tmp_path)
    with sf() as s:
        assert store.get_setting(s, "k") is None
        assert store.get_setting(s, "k", "d") == "d"
        store.set_setting(s, "k", "v1")
        store.set_setting(s, "k", "v2")
        assert store.get_setting(s, "k") == "v2"


def test_run_lifecycle(tmp_path):
    _, sf = setup(tmp_path)
    with sf() as s:
        run = store.create_run(s, "2026-01-01/10-00-00", "replay", "singles", 60.0, "files", "v1")
        assert run.status == "running" and run.ended_at is None
        store.add_call(s, run.id, make_call(2, 20.0), 0.3, 1300, 60.0)
        c = store.add_call(s, run.id, make_call(1, 10.0), 0.2, 700, 60.0)
        assert c.t_s == 10.0 / 60.0 and c.cams == "0 1" and c.flags == "a b"
        store.finish_run(s, run.id, "done")
        r = store.get_run(s, run.id)
        assert r.n_events == 2 and r.ended_at is not None and r.status == "done"
        assert [c.event for c in store.list_calls(s, run.id)] == [1, 2]
        r2 = store.create_run(s, "x", "replay", "singles", 60.0, "files", "v1")
        assert [r.id for r in store.list_runs(s)] == [r2.id, run.id]
        assert store.get_run(s, 999) is None


def test_mark_interrupted(tmp_path):
    _, sf = setup(tmp_path)
    with sf() as s:
        run = store.create_run(s, "t", "replay", "singles", 60.0, "files", "v1")
        done = store.create_run(s, "t", "replay", "singles", 60.0, "files", "v1")
        store.finish_run(s, done.id, "done")
        store.mark_interrupted(s)
        assert store.get_run(s, run.id).status == "stopped"
        assert store.get_run(s, run.id).ended_at is not None
        assert store.get_run(s, done.id).status == "done"
