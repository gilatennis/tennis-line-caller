from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from .db import Call, Run, Setting


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def get_setting(s: Session, key: str, default: str | None = None) -> str | None:
    row = s.get(Setting, key)
    return row.value if row else default


def set_setting(s: Session, key: str, value: str) -> None:
    row = s.get(Setting, key)
    if row:
        row.value = value
    else:
        s.add(Setting(key=key, value=value))
    s.commit()


def delete_setting(s: Session, key: str) -> None:
    row = s.get(Setting, key)
    if row:
        s.delete(row)
        s.commit()


def create_run(s: Session, take, mode, take_mode, fps, source, engine_version) -> Run:
    run = Run(
        take=take,
        started_at=_now(),
        mode=mode,
        take_mode=take_mode,
        fps=fps,
        source=source,
        engine_version=engine_version,
        status="running",
        n_events=0,
    )
    s.add(run)
    s.commit()
    return run


def finish_run(s: Session, run_id: int, status: str, error: str | None = None) -> None:
    s.execute(update(Run).where(Run.id == run_id).values(status=status, error=error, ended_at=_now()))
    s.commit()


def add_call(s: Session, run_id: int, call, delay_s: float, emit_frame: int, fps: float) -> Call:
    row = Call(
        run_id=run_id,
        event=call.event,
        rally=call.rally,
        t=call.t,
        t_s=call.t / fps,
        half=call.half,
        call=call.call,
        signed_distance=call.signed_distance,
        x=call.x,
        z=call.z,
        cams=" ".join(str(c) for c in call.cams),
        flags=" ".join(call.flags),
        rejected=call.rejected,
        delay_s=delay_s,
        emit_frame=emit_frame,
    )
    s.add(row)
    s.execute(update(Run).where(Run.id == run_id).values(n_events=Run.n_events + 1))
    s.commit()
    return row


def list_runs(s: Session) -> list[Run]:
    return list(s.scalars(select(Run).order_by(Run.started_at.desc(), Run.id.desc())))


def get_run(s: Session, run_id: int) -> Run | None:
    s.expire_all()
    return s.get(Run, run_id)


def list_calls(s: Session, run_id: int) -> list[Call]:
    return list(s.scalars(select(Call).where(Call.run_id == run_id).order_by(Call.event, Call.id)))


def mark_interrupted(s: Session) -> None:
    s.execute(update(Run).where(Run.status == "running").values(status="stopped", ended_at=_now()))
    s.commit()
