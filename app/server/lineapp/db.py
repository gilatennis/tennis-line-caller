from datetime import datetime
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import (
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    create_engine,
    event,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

SERVER_DIR = Path(__file__).resolve().parents[1]


class Base(DeclarativeBase):
    pass


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String, primary_key=True)
    value: Mapped[str] = mapped_column(String)


class Run(Base):
    __tablename__ = "runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    take: Mapped[str] = mapped_column(String)
    started_at: Mapped[datetime] = mapped_column(DateTime)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    mode: Mapped[str] = mapped_column(String)
    take_mode: Mapped[str] = mapped_column(String)  # take.json mode when the run started
    fps: Mapped[float] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String)
    engine_version: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String)  # running|done|stopped|error
    error: Mapped[str | None] = mapped_column(String, nullable=True)
    n_events: Mapped[int] = mapped_column(Integer, default=0)


class Call(Base):
    __tablename__ = "calls"
    __table_args__ = (Index("ix_calls_run_id", "run_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id"))
    event: Mapped[int] = mapped_column(Integer)
    rally: Mapped[int] = mapped_column(Integer)
    t: Mapped[float] = mapped_column(Float)  # engine frame time
    t_s: Mapped[float] = mapped_column(Float)
    half: Mapped[str] = mapped_column(String)
    call: Mapped[str] = mapped_column(String)
    signed_distance: Mapped[float] = mapped_column(Float)
    x: Mapped[float] = mapped_column(Float)
    z: Mapped[float] = mapped_column(Float)
    cams: Mapped[str] = mapped_column(String)  # space-separated ids
    flags: Mapped[str] = mapped_column(String)  # space-separated
    rejected: Mapped[str] = mapped_column(String)
    delay_s: Mapped[float] = mapped_column(Float)
    emit_frame: Mapped[int] = mapped_column(Integer)


def make_engine(db_path) -> Engine:
    """check_same_thread=False + WAL so the worker thread and request handlers can both write.
    Every thread must use its own Session."""
    engine = create_engine(f"sqlite:///{Path(db_path).resolve()}", connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    return engine


def migrate(db_path) -> None:
    cfg = Config(str(SERVER_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(SERVER_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{Path(db_path).resolve()}")
    command.upgrade(cfg, "head")


def session_factory(engine: Engine) -> sessionmaker:
    return sessionmaker(engine, expire_on_commit=False)
