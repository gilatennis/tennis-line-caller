# Operator App (Part 2) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A browser app, served from the GPU machine, that plays a recorded take as if it were the cameras and shows camera tiles, click-to-calibrate, a Singles / Doubles switch, live IN / OUT calls and a history of runs.

**Architecture:** One FastAPI process. A `RunManager` owns one worker thread that drives the existing replay engine (`replay.Replay`) through a new shared `ReplaySession`, the same code `replay_take.py` uses, so app calls and terminal calls cannot drift apart. The worker hands events to the event loop with `loop.call_soon_threadsafe`; a broadcaster pushes them to every WebSocket client, with calls never dropped and previews latest-only. Runs, calls and the app's switches go in SQLite (SQLAlchemy 2.0 + one Alembic migration). The React + TypeScript SPA (Vite) is built to static files that FastAPI serves.

**Tech Stack:** Python 3 (`~/.pyenv/versions/tennis-analysis-env`), FastAPI, uvicorn, Pydantic v2, SQLAlchemy 2.0, Alembic, pytest + `TestClient`; Node 20.19, Vite, React 18, TypeScript, Vitest + Testing Library.

**Spec:** `docs/superpowers/specs/2026-12-09-operator-app-design.md` (approved 2026-12-09). Read sections 2–6b, 8, 9.

## Global Constraints

- **Same engine, same calls:** the app adds no line-calling logic. For a take, mode and source, the app's calls equal `replay_take.py --mode <mode> --source <source>` in the stored fields: event, rally, t, half, call, signed_distance, x, z, cams, flags, rejected, delay_s, emit_frame (spec §2, anti-goal "second copy of the logic"). The engine reads halves from the repo's `cameras.json` (`rig.half_of_camera` uses the default path); `Paths.rig_file` only feeds the Cameras API.
- **Files vs SQLite (spec §8, §9):** the app never writes `take.json`, `cameras.json` or anything in `recordings/`. It writes calibration only through the Calibrate screen into `calibration/<date>/`, in exactly the format `calibrate_court.py` writes. The offline tools never import app code or open `app.db`.
- **One run at a time:** a second start returns **409 Conflict**. While a run is active, calibration writes and settings changes return **409**.
- **Calls are never dropped; previews may be.** A slow client must not slow the run or lose a call (spec D6).
- **Previews:** JPEG, longest side 640 px, about 10 fps per camera, sent as binary WebSocket messages: byte 0 = camera id, rest = JPEG bytes. The run itself uses the full-resolution data.
- **Playback pacing:** cached detections are paced to real time (frame `f` is due at `f / fps` seconds after the start). `source=detect` runs as fast as the GPU allows.
- **Excluded takes:** takes whose `take.json` has `"excluded": true` (for example `2026-09-15/09-20-36`) are never listed and are refused by every endpoint that takes a take id (404).
- **Take ids** are matched against `^\d{4}-\d{2}-\d{2}/\d{2}-\d{2}-\d{2}$` before they touch the filesystem; anything else gets 404.
- **Camera layout comes from `position`** in `cameras.json` (via `rig.load_rig()`), never from camera ids. Grid: row 1 `BASELINE_FAR`; row 2 `NET_FAR_LEFT` | `NET_FAR_RIGHT`; row 3 `NET_NEAR_LEFT` | `NET_NEAR_RIGHT`; row 4 `BASELINE_NEAR`.
- **No auth.** The server listens on `0.0.0.0:8100` by default (home network + Tailscale). CORS allows only `http://localhost:5173` (the Vite dev server).
- **Tests:** new Python code is tested with pytest (`app/server/tests`). The existing `processing` unittest suite must stay green: `cd processing && ~/.pyenv/versions/tennis-analysis-env/bin/python -m unittest -q`. Frontend: `npm test` (Vitest) and `npm run build` with no TypeScript errors.
- **Never use take `2026-09-15/09-20-36`.** Don't run `process_take.py` on the labelled takes; its detect stage is stale and takes about 20 minutes.
- **Mid-run tests are deterministic:** tests that need "a run in progress" use a gate (a `threading.Event` the worker waits on after a given frame, set through `RunManager(..., gate=(frame, event))`), never `sleep` timing. pytest uses `pytest-timeout` (10 s default) so a hung thread fails instead of blocking.
- **Not in this part:** the serve rule, the Match / Practice switch (Part 3, which adds its own migration), live `CameraSource` and speed work (Part 4).

## Review Focus

1. **A browser disconnects or lags mid-run** (MacBook sleeps, Tailscale stalls): the run carries on, every call is stored, the other clients keep getting calls, and a client that reconnects gets the run state and all calls so far from `GET /api/runs/current`. Tests: Task 4 (stalled client), Task 5 (reconnect).
2. **Stop pressed mid-run, or the server shut down mid-run:** the worker stops within about 1 s, the run row gets `status="stopped"` and `ended_at`, and the next start works. Tests: Task 4, Task 5 (lifespan shutdown).
3. **The worker crashes** (unreadable video, bad detections file): state becomes `error` with the message, the run row gets `status="error"`, clients get a `run_state` message, and a new start is allowed. Test: Task 4.
4. **A take that can't run:** no `analysis/detections.csv` (source cache) gives 422 with "run process_take.py first"; cameras without calibration are simply ignored by the engine, the way `replay_take.py` ignores them; an excluded take or a malformed take id gives 404. Tests: Task 5, Task 6.
5. **Two open tabs** (MacBook and the machine itself): both get the same calls and state; a second start from either gives 409; changing the switch from one tab during a run gives 409. Tests: Task 4, Task 5, Task 6.

---

## File structure

```
app/
  server/
    requirements.txt          fastapi, uvicorn[standard], sqlalchemy, alembic, pytest, pytest-timeout
    pytest.ini                testpaths = tests; pythonpath = . ../../processing ../../processing/tools
    alembic.ini, migrations/  one migration: settings, runs, calls
    lineapp/
      __main__.py             python -m lineapp [--host] [--port] [--db]
      config.py               Paths (repo root, recordings, calibration, rig file, db, web dist)
      main.py                 create_app(paths) -> FastAPI; lifespan; static SPA
      db.py                   engine/session factory; models (Setting, Run, Call)
      store.py                repository functions over db.py
      takes.py                take id validation, take listing, calib dir for a take
      broadcaster.py          per-client queues; calls unbounded, previews latest-only
      runs.py                 RunManager (worker thread, states, pacing, previews)
      previews.py             PreviewReader: decode + downscale + JPEG at ~10 fps
      schemas.py              Pydantic request/response and WebSocket message models
      routers/ health.py takes.py settings.py runs.py cameras.py calibration.py ws.py
    tests/                    conftest.py (synthetic take + calibration in tmp_path) + test_*.py
  web/                        Vite React-TS app; build output app/web/dist (git-ignored)
    src/ api.ts ws.ts types.ts layout.ts App.tsx screens/{Cameras,Calibrate,Live,History}.tsx
processing/
  replay_session.py           NEW: cache_frames, detect_frames, ReplaySession (moved out of replay_take)
  calib_session.py            NEW: click state + fit, moved out of calibrate_court's handler
  tools/replay_take.py        uses ReplaySession
  tools/calibrate_court.py    uses calib_session
```

---

### Task 1: Shared replay session (engine stays byte-identical)

**Files:**
- Create: `processing/replay_session.py`, `processing/test_replay_session.py`
- Modify: `processing/tools/replay_take.py` (`cache_frames`, `detect_frames` and the loop in `run` move out)

**Interfaces:**
- Produces:
  - `cache_frames(take_dir) -> (n_frames, cams, iterator)` and `detect_frames(take_dir) -> (n_frames, cams, iterator)`, unchanged, moved from `replay_take.py` (which re-exports them so `test_replay_take.py` keeps passing).
  - `class ReplaySession(take_dir, calib_dir, mode=None, fps=None, source="cache", seconds=None)` with attributes `fps: float`, `mode: str`, `moves: dict`, `n_frames: int`, `cameras: list[int]`, `cals: dict[int, CameraCalibration]`, and method `steps() -> Iterator[tuple[int, list[Announced]]]`: one item per frame the source yields below `n_frames` (the announcements from `Replay.push`; with `source=detect` the source may end early when a video runs out), then one final item `(n_frames, rp.finish(n_frames))`. Keep `finish(n_frames)` exactly as `run` does today, even after an early end: byte identity matters more than tidiness.
  - `ReplaySession` raises `FileNotFoundError` naming `analysis/detections.csv` when source is cache and the file is missing.

- [ ] **Step 1: Record the baseline.** For takes `10-58-29`, `11-05-57`, `11-18-43`, run `~/.pyenv/versions/tennis-analysis-env/bin/python processing/tools/replay_take.py 2026-09-15/<t> --quiet` (this rewrites the tool's own `analysis/replay/` output, which is fine) and copy each `recordings/2026-09-15/<t>/analysis/replay/calls.csv` to `.superpowers/sdd/operator-app/baseline/<t>.replay.csv`.
- [ ] **Step 2: Write failing tests** in `processing/test_replay_session.py` (unittest, using `replay_fixtures` to build a synthetic take in a temp dir):
  - `test_steps_yield_every_frame_then_finish`: frames from `steps()` are `0..n_frames-1` followed by `n_frames`.
  - `test_steps_calls_match_fixture_expectation`: on the same synthetic take `test_replay_take.py::test_writes_calls_and_summary` uses, the calls from `steps()` are the two it expects (IN then OUT, same halves). (Step 6's byte-identity check on real takes is the real proof that `run` is unchanged.)
  - `test_missing_detections_raises`: `ReplaySession(take_without_detections, calib)` raises `FileNotFoundError` whose message contains `detections.csv`.
- [ ] **Step 3: Run** `cd processing && $PY -m unittest test_replay_session -v`. Expected: FAIL (`No module named 'replay_session'`).
- [ ] **Step 4: Implement** `replay_session.py`; make `replay_take.run` iterate `ReplaySession.steps()` and keep its printing, CSV and summary exactly as now.
- [ ] **Step 5: Run** the whole `processing` suite. Expected: all pass.
- [ ] **Step 6: Byte-identity check.** Rerun step 1's three commands and `cmp` each new `replay/calls.csv` with its baseline. Expected: all three identical.
- [ ] **Step 7: Commit** `refactor: ReplaySession shared by replay_take and the app`.

### Task 2: Server skeleton, config, test harness

**Files:**
- Create: `app/server/requirements.txt`, `app/server/pytest.ini`, `app/server/lineapp/{__init__,__main__,config,main,takes}.py`, `app/server/lineapp/routers/{__init__,health}.py`, `app/server/tests/{conftest,test_health,test_take_ids}.py`
- Modify: `.gitignore` (add `app/web/dist/`, `app/web/node_modules/`, `app/server/*.db`, `app/server/*.db-wal`, `app/server/*.db-shm`, `.superpowers/`)

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class Paths: root: Path; recordings: Path; calibration: Path; rig_file: Path; db: Path; web_dist: Path`, and `Paths.default(db: Path | None = None)` (root = repo root; db default `app/server/app.db`).
  - `create_app(paths: Paths, speed: float | None = 1.0) -> FastAPI`. `speed` goes to the RunManager (Task 4); `None` means unpaced, for tests and the end-to-end check. It stores `paths` on `app.state.paths`, includes the routers under `/api`, and mounts `paths.web_dist` as an SPA when it exists: unknown non-`/api` paths return `index.html`.
  - `GET /api/health -> {"status": "ok", "engine_version": str}`. `engine_version` is `git rev-parse --short HEAD`, or `"unknown"`.
  - `lineapp/__init__.py` puts `<repo>/processing` and `<repo>/processing/tools` on `sys.path` (the existing tools' pattern), so `python -m lineapp` imports `replay_session`, `calib_session`, `rig` etc. without `pytest.ini`.
  - `takes.py` (used from Task 5 on): `TAKE_RE = r"^\d{4}-\d{2}-\d{2}/\d{2}-\d{2}-\d{2}$"`; `resolve(paths, take_id) -> Path` raises `TakeNotFound` for a malformed, missing or excluded take (`match_settings.is_excluded`); `calib_dir(paths, take_id) -> Path` = `calibration/<date>`; `list_takes(paths) -> list[dict]` (Task 6 serves it): newest first, excluded skipped, and a take whose `take.json` is invalid is listed with `"error": "<message>"` instead of breaking the list.
  - Fixtures in `conftest.py`: `paths` (a tmp repo: `recordings/2026-01-01/10-00-00/` with a synthetic take built by `replay_fixtures` on cameras 0 and 1 (near half in the repo rig, as in `test_replay_take.py`), and `camera_0_BASELINE_NEAR.mp4` and `camera_1_NET_NEAR_LEFT.mp4` written with `cv2.VideoWriter`: 1280×720, 30 fps, at least as many frames as the synthetic take (and ≥ 120), each frame showing its frame number so tests can tell frames apart, `calibration/2026-01-01/cam<N>.json`, a `cameras.json` with six cameras); `client` (`TestClient(create_app(paths))` used as a context manager so the lifespan runs).
  - `python -m lineapp --host 0.0.0.0 --port 8100 [--db PATH] [--speed 1.0]` starts uvicorn; `__main__` maps `--speed 0` to `create_app(..., speed=None)` (unpaced).

- [ ] **Step 1:** Install the deps into the env: `$PY -m pip install -r app/server/requirements.txt`. Pin the versions pip resolves in `requirements.txt`.
- [ ] **Step 2: Failing tests** `test_take_ids` (`resolve` rejects `"../../etc"`, `"2026-01-01"`, a missing take and an excluded take with `TakeNotFound`; accepts the fixture take), `test_health_reports_ok` (status 200, `status == "ok"`, `engine_version` is a non-empty str) and `test_spa_fallback_serves_index` (with a `web_dist` holding `index.html` containing `SPA`, `GET /history` returns 200 and contains `SPA`; `GET /api/nope` returns 404).
- [ ] **Step 3: Run** `cd app/server && $PY -m pytest -q`. Expected: FAIL (import error).
- [ ] **Step 4: Implement.**
- [ ] **Step 5: Run.** Expected: PASS. Also run the processing suite. Expected: all pass.
- [ ] **Step 6: Commit** `feat(app): FastAPI skeleton, config and test harness`.

### Task 3: SQLite store (models, Alembic migration, repository)

**Files:**
- Create: `app/server/lineapp/{db,store}.py`, `app/server/alembic.ini`, `app/server/migrations/` (env.py + `0001_initial.py`), `app/server/tests/test_store.py`

**Interfaces:**
- Produces, in `db.py`, SQLAlchemy 2.0 typed models:
  - `Setting(key: str PK, value: str)`
  - `Run(id: int PK, take: str, started_at: datetime, ended_at: datetime | None, mode: str, take_mode: str  # the take.json mode when the run started (spec §9), fps: float, source: str, engine_version: str, status: str  # running|done|stopped|error, error: str | None, n_events: int = 0)`
  - `Call(id: int PK, run_id: FK runs.id, event: int, rally: int, t: float  # engine frame time, t_s: float, half: str, call: str, signed_distance: float, x: float, z: float, cams: str  # space-separated ids, flags: str  # space-separated, rejected: str, delay_s: float, emit_frame: int)`, with an index on `run_id`.
  - `make_engine(db_path) -> Engine`: `connect_args={"check_same_thread": False}` and `PRAGMA journal_mode=WAL` on connect, so the worker thread and request handlers can both write. `migrate(db_path)`: Alembic `upgrade head` programmatically, with `Config` built from absolute paths (`script_location`, `sqlalchemy.url`) so it works from any cwd; `env.py` does **not** call `fileConfig` (it would silence uvicorn's loggers). `session_factory(engine)`. Every thread uses its own `Session`; sessions are never shared across threads.
- Produces, in `store.py` (each function takes a `Session`):
  - `get_setting(s, key, default=None) -> str | None`; `set_setting(s, key, value)`
  - `create_run(s, take, mode, take_mode, fps, source, engine_version) -> Run`; `finish_run(s, run_id, status, error=None)` (sets `ended_at`)
  - `add_call(s, run_id, call: BounceCall, delay_s, emit_frame, fps) -> Call` (stores `t = call.t` and `t_s = call.t / fps`; increments `runs.n_events`; commits)
  - `list_runs(s) -> list[Run]` (newest first); `get_run(s, run_id) -> Run | None`; `list_calls(s, run_id) -> list[Call]` (by event)
  - `mark_interrupted(s)`: any run still `running` becomes `stopped`. Called at startup so a crash doesn't leave a run "running" forever.

- [ ] **Step 1: Failing tests:** `test_migrate_creates_tables` (after `migrate` on a tmp db, the tables `settings`, `runs`, `calls` exist, inspected with `sqlalchemy.inspect`); `test_settings_roundtrip`; `test_run_lifecycle` (create, add two calls, finish `done`: `n_events == 2`, `ended_at` set, calls in event order); `test_mark_interrupted` (a `running` run becomes `stopped`).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** Write the migration by hand to match the models; `create_app` calls `migrate(paths.db)` and `mark_interrupted` in its lifespan.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(app): SQLite store with Alembic migration`.

### Task 4: Broadcaster and RunManager (no HTTP yet)

**Files:**
- Create: `app/server/lineapp/{broadcaster,runs,previews}.py`, `app/server/tests/{test_broadcaster,test_runs}.py`

**Interfaces:**
- Consumes: `ReplaySession` (Task 1), the `store` functions (Task 3).
- Produces:
  - `class Broadcaster`: `register() -> Client` and `unregister(client)`; `publish(msg: dict)` (JSON, every client, never dropped); `publish_preview(cam: int, jpeg: bytes)` (each client keeps only the newest preview per camera). `publish_threadsafe(msg)` and `publish_preview_threadsafe(cam, jpeg)` hand over from the worker thread via `loop.call_soon_threadsafe`. `Client.next() -> dict | bytes` (async): calls and state messages go before previews.
  - `class PreviewReader(take_dir, fps, every: int)`: cameras come from the take's `camera_*.mp4` files, not from the detections (a camera with a video but no detections still gets a preview); a video shorter than the take simply stops producing previews for that camera. With `source=detect` the videos are decoded twice (detector + previews); accepted for Part 2. `frame(f) -> dict[int, bytes]`, the JPEGs for frame `f` when `f % every == 0`, else `{}`. It reads the videos in order, uses `grab()` for skipped frames, and keeps the longest side at 640 px. `every = max(1, round(fps / 10))`.
  - `class RunManager(paths, session_factory, broadcaster, speed: float | None = 1.0)`:
    - `state -> Literal["idle","running","stopping","error"]`, `current_run_id: int | None`, `error: str | None`;
    - `start(take: str, mode: str, source: str) -> int`: runs **in the caller's thread**: checks busy (raises `RunBusy` unless idle or error), builds the `ReplaySession` (so a missing `detections.csv` raises `FileNotFoundError` to the request, not into the worker), creates the run row (with `take_mode` from `match_settings.load_mode(take_dir)` and the session's `fps`), then starts the thread and returns the run id. State changes are guarded by a `threading.Lock`.
    - `stop(timeout=5.0)`: sets the stop event and joins. It blocks, so async routes call it through `run_in_threadpool`; it returns within 1 s at real-time speed because pacing waits on the stop event.
    - `snapshot() -> dict` (`{"state", "run_id", "take", "mode", "source", "frame", "n_frames", "fps", "error"}`).
    - `speed`: frame `f` is due at `t0 + f / (fps * speed)`; the worker waits with `stop_event.wait(timeout)` (never `time.sleep`). `speed=None` means unpaced.
    - `gate: tuple[int, threading.Event] | None` (tests only): after pushing that frame, the worker waits on the event, so tests can act on a run that is certainly in progress.
    - `bind_loop(loop)`: the lifespan gives the manager the running event loop; the `*_threadsafe` publishes skip silently once the loop is closed (shutdown).
  - WebSocket JSON messages (also in `schemas.py`):
    - `{"type":"run_state", **snapshot()}` on every state change;
    - `{"type":"progress","frame":int,"n_frames":int}` at most 4 per second;
    - `{"type":"call","run_id":int,"event":int,"rally":int,"t_s":float,"half":str,"call":"IN"|"OUT","signed_distance":float,"x":float,"z":float,"cams":[int],"flags":[str],"rejected":str,"delay_s":float}`.
- Worker loop, with its own DB `Session`, per `ReplaySession.steps()` item: wait until it is due (pacing), store each announcement (`add_call` commits) **then** publish it as a `call`, publish previews from `PreviewReader.frame(f)`, check the stop event. On normal end: `done`. On stop: `stopped`. On exception: `error`, with `str(exc)`. In every case the worker closes the run row and publishes `run_state`, then the state returns to `idle`, or stays `error` until the next start.

- [ ] **Step 1: Failing tests** (`speed=None`, the conftest synthetic take; a fixture runs an asyncio loop in a background thread and passes it to `bind_loop`, so the thread-safe hand-over is exercised for real):
  - `test_run_stores_and_publishes_same_calls_as_replay_take`: the stored calls' `(event, t_s, half, call, signed_distance)` equal `replay_take.run(...)`'s rows for the same take and mode.
  - `test_second_start_raises_busy`.
  - `test_stop_ends_run_as_stopped`: with `speed=1.0` and a gate at frame 5, start, wait for the gate, release it, call `stop()`: it returns in under 1 s, run status `stopped`, state `idle`.
  - `test_missing_detections_raises_before_thread`: `start` on a take without `detections.csv` raises `FileNotFoundError`, no run row is created and the state stays `idle`.
  - `test_worker_exception_sets_error_and_allows_restart`: monkeypatch `ReplaySession.steps` to raise `RuntimeError("boom")`. Expected: state `error`, run `status=error`, `error="boom"`; a following `start` succeeds.
  - `test_slow_client_does_not_lose_calls` (broadcaster): one client never reads; after 1000 previews and 50 calls, a second client receives all 50 calls in order, and the stalled client holds at most one preview per camera plus the 50 calls.
  - `test_preview_reader_downscales_and_thins`: frames with `f % every != 0` give `{}`; the JPEG decodes with longest side 640.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(app): RunManager worker thread and broadcaster`.

### Task 5: Runs API and WebSocket

**Files:**
- Create: `app/server/lineapp/schemas.py` (if not already present), `app/server/lineapp/routers/{runs,ws}.py`, `app/server/tests/{test_runs_api,test_ws}.py`
- Modify: `main.py` (create the Broadcaster and RunManager in the lifespan; stop the run on shutdown)

**Interfaces:**
- Consumes: Task 4.
- Produces:
  - `POST /api/runs {"source": "cache"|"detect"}`: runs the **selected take** (`settings.take`) with the current `mode` setting, so take and mode always belong together (Task 6 adds the settings; until then the route reads the settings keys `take` and `mode` from the store directly, and the tests set them). Returns 201 with `{"run_id": int}`. The checks happen in the request, before 201, via `RunManager.start`. Errors:
    - 422 if no take is selected;
    - 409 if busy;
    - 404 if the take is malformed, missing or excluded;
    - 422 with detail `"<take>: no analysis/detections.csv; run process_take.py first"`.
  - `POST /api/runs/current/stop`: 200 with the snapshot; 409 when idle.
  - `GET /api/runs/current`: `{"state": snapshot, "calls": [call message ...]}` for the active run; when idle (also after a server restart), the newest `runs` row from the DB with state `idle`; `{"state": snapshot, "calls": []}` when there are no runs.
  - `GET /api/runs`: a list of `{"id","take","started_at","ended_at","mode","source","status","n_events"}`.
  - `GET /api/runs/{id}`: that row plus `"calls"`. 404 if unknown.
  - `WS /ws`: on connect, registers the client with the broadcaster **first**, then sends one `run_state`, then forwards broadcaster messages: JSON as text, previews as binary. (A call can therefore arrive both in `GET /api/runs/current` and on the socket; the browser merges by `(run_id, event)`, Task 10.)
  - Dependency providers `get_run_manager`, `get_session`, `get_paths` (in `main.py`), so tests can override them.

- [ ] **Step 1: Failing tests:**
  - `test_start_run_then_history_lists_it`;
  - `test_start_twice_409`;
  - `test_start_without_detections_422`;
  - `test_start_excluded_or_malformed_take_404` (`"../../etc"`, and a take whose `take.json` has `excluded: true`);
  - `test_ws_receives_state_and_calls` (app built with `create_app(paths, speed=None)`; `client.websocket_connect("/ws")`: the first message is `run_state`; after a start, `call` messages arrive with the stored events in order; the test reads with `receive()` and skips binary preview messages);
  - `test_current_returns_calls_so_far_after_reconnect` (gate at a frame after the first call: `GET /api/runs/current` during the run returns state `running` and the calls so far);
  - `test_current_when_idle_returns_newest_run`;
  - `test_shutdown_stops_active_run` (gate holds the run; leaving the `TestClient` context leaves the run row `stopped`).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(app): runs REST API and /ws WebSocket`.

### Task 6: Takes and settings API

**Files:**
- Create: `app/server/lineapp/routers/{takes,settings}.py`, `app/server/tests/{test_takes,test_settings}.py`

**Interfaces:**
- Produces:
  - `GET /api/takes`: `takes.list_takes` (Task 2): `[{"id": "2026-09-15/11-05-57", "mode": str, "cameras": [int], "has_detections": bool, "duration_s": float | None, "error"?: str}]`. `mode` comes from `match_settings.load_mode`.
  - `GET /api/settings`: `{"take": str | None, "mode": "singles"|"doubles", "take_mode": str | None}` (`take_mode` = the selected take's `take.json` mode, shown beside the switch, spec §9).
  - `PUT /api/settings {"take"?: str, "mode"?: str}`: when `take` changes and `mode` isn't given, mode is set from that take's `take.json` (spec §6b). Builder's reading: this happens on every take change, not only for a take never run before (simpler, and the switch can always be flipped back). Errors: 409 during a run; 404 for a bad take; 422 for a mode that isn't `singles` or `doubles`.

- [ ] **Step 1: Failing tests:**
  - `test_takes_lists_newest_first_and_skips_excluded`;
  - `test_takes_reports_has_detections`;
  - `test_takes_lists_invalid_take_json_with_error`;
  - `test_settings_reports_take_mode`;
  - `test_settings_default_mode_singles`;
  - `test_selecting_take_takes_mode_from_take_json` (a take with `{"mode":"doubles"}`);
  - `test_explicit_mode_overrides`;
  - `test_settings_locked_during_run_409`;
  - `test_settings_never_writes_take_json` (the file's bytes are unchanged after `PUT`).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** `POST /api/runs` (Task 5) now reads `mode` from settings.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(app): takes list and singles/doubles setting`.

### Task 7: Cameras API (layout, still frame, discovery)

**Files:**
- Create: `app/server/lineapp/routers/cameras.py`, `app/server/tests/test_cameras.py`

**Interfaces:**
- Produces:
  - `?take=` is optional on every camera route; it defaults to `settings.take` (422 if neither). `read_frame` is imported from `calibrate_court` here; Task 8 moves it to `calib_session` (and `calibrate_court` keeps re-exporting it).
  - `GET /api/cameras?take=<id>`: `[{"id", "position", "half", "has_video", "fps", "calibrated", "rms_px"}]` for every camera in the rig, using `rig.load_rig(paths.rig_file)`. `has_video` means the take has a `camera_<id>_*.mp4`; `calibrated` means `calibration/<date>/cam<id>.json` exists. A camera without a video is still listed (it shows as the grey "offline" tile).
  - `GET /api/cameras/{id}/frame?take=<id>&n=0&overlay=0|1`: a full-size JPEG of that frame; with `overlay=1` and a calibration, it is drawn with `court_draw.draw_court_overlay`. 404 if there is no video.
  - `POST /api/cameras/discover`: runs `CameraDiscovery(str(paths.rig_file), claim_clock=False).discover()` in `run_in_threadpool`, then answers from `all_cameras` (`discover()` returns only the available ones): `[{"id","position","available","ip","state"}]` with `state = health.state if health else "offline"`. The discovery class comes from a dependency `get_discovery`, so tests use a fake.

- [ ] **Step 1: Failing tests:**
  - `test_cameras_listed_from_rig_positions` (six cameras; a re-numbered rig file still gives the same positions);
  - `test_camera_without_video_is_listed_offline`;
  - `test_frame_returns_jpeg` (status 200, `image/jpeg`, decodes to the video size);
  - `test_discover_uses_injected_discovery` (the fake has one available and one offline camera; both are listed, with their states).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(app): cameras API`.

### Task 8: Calibration session shared by the tool and the app

**Files:**
- Create: `processing/calib_session.py`, `processing/test_calib_session.py`, `app/server/lineapp/routers/calibration.py`, `app/server/tests/test_calibration_api.py`
- Modify: `processing/tools/calibrate_court.py` (`load_clicks`, `save_clicks`, `read_frame`, `fit_camera` and the click state move to `calib_session`; the tool keeps its page and HTTP handler and re-exports the moved functions)

**Interfaces:**
- Produces:
  - `class CalibSession(take_dir: Path, calib_dir: Path, cameras: Iterable[int])`, with a lock inside. Methods:
    - `view(cam) -> dict`: the same keys `/state` returns today, plus `key_points`, `key_pts_xz`, `line_geom`;
    - `click(cam, kind, name, u, v, frame) -> dict`;
    - `delete(cam, kind, name, index=None) -> dict`;
    - `set_frame(cam, frame) -> dict`;
    - `fit(cam) -> dict` (`{"rms_px","flags","k1","k2"}`).

    Errors raise `ValueError` with today's messages ("frame mismatch; reload the page", "unknown point X", "bad camera N").
  - `CalibSession(..., fit_fn=None)`: when `fit_fn` is None, `fit` uses `calib_session.fit_camera`; the app passes nothing. To keep the existing tool test working, `calibrate_court.make_handler` passes `fit_fn=lambda take, calib, cam: calibrate_court.fit_camera(take, calib, cam)` so `test_calibrate_court.py`'s monkeypatch of `calibrate_court.fit_camera` (lines 58-65) still takes effect and that test stays unchanged.
  - Clicks live per calibration dir (`calibration/<date>/clicks_cam<N>.json`), shared by every take of that date. The app keeps one `CalibSession` per calib dir (cached on `app.state`), so two takes of one date see the same clicks.
  - App routes, which 409 while a run is active and turn `ValueError` into 422 with the message:
    - every route takes `?take=` (default `settings.take`): fit and frame reads use that take's video
    - `GET /api/calibration/{cam}`
    - `POST /api/calibration/{cam}/click {kind,name,u,v,frame}`
    - `POST /api/calibration/{cam}/delete {kind,name,index?}`
    - `POST /api/calibration/{cam}/frame {frame}`
    - `POST /api/calibration/{cam}/fit`
    - `GET /api/calibration/{cam}/overlay?take=` (PNG; 404 if none)

- [ ] **Step 1: Failing tests:**
  - `test_calib_session_click_persist_reload` (unittest: click a point, make a new session on the same dirs, `view` shows it);
  - `test_frame_mismatch_raises`;
  - `test_fit_writes_same_files_as_tool` (a fit through the session writes `cam<N>.json` and `overlay_cam<N>.png` into `calib_dir`; the clicks are at least 6 `court.KEY_POINTS` projected through a known calibration that keeps them inside the 1280×720 frame, since `make_cal` puts the baselines off-image);
  - `test_calibration_api_locked_during_run_409`;
  - `test_calibration_api_bad_point_422`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** `calibrate_court.make_handler` now delegates to `CalibSession`.
- [ ] **Step 4: Run** the processing suite (including `test_calibrate_court.py`, unchanged) and the app suite. Expected: all pass.
- [ ] **Step 5: Commit** `refactor: CalibSession shared by calibrate_court and the app`.

### Task 9: Call still (bounce frame with court lines)

**Files:**
- Modify: `app/server/lineapp/routers/runs.py`, `app/server/tests/test_runs_api.py`

**Interfaces:**
- Produces: `GET /api/runs/{id}/calls/{event}/still`, a JPEG of frame `round(call.t)` (the stored engine frame time) from the call's first camera that has a calibration (a deliberate simplification of the spec's "best camera"). The court overlay is drawn on it, plus a circle at the bounce's image position `calibration.court_to_image(cal, [(x, z)])`. Errors: 404 if the run, the event or every camera's video is missing.

- [ ] **Step 1: Failing test** `test_call_still_returns_jpeg_with_marker` (status 200, `image/jpeg`; the decoded image differs from the raw frame near the projected bounce point) and `test_call_still_unknown_event_404`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(app): call still endpoint`.

### Task 10: Web scaffold, typed API client, WebSocket client, top bar

**Files:**
- Create: `app/web/` non-interactively with `npm create vite@6 web -- --template react-ts --no-interactive` (run in `app/`; if that version's prompt differs, scaffold by hand: same files), then pin React 18: `npm i react@18 react-dom@18 && npm i -D @types/react@18 @types/react-dom@18 vitest jsdom @testing-library/react @testing-library/jest-dom @testing-library/user-event`. Add `"test": "vitest run"` to `package.json`. Commit `package-lock.json`. Then `src/{types,api,ws,layout}.ts`, `src/App.tsx`, `src/components/TopBar.tsx`, `src/*.test.ts(x)`, `src/setupTests.ts`.
- Modify: `app/web/vite.config.ts`: `/// <reference types="vitest/config" />`; proxy `/api` to `http://localhost:8100` and `/ws` to `ws://localhost:8100` with `ws: true`; `test: {environment: "jsdom", setupFiles: "src/setupTests.ts"}`.

**Interfaces:**
- Consumes: the REST shapes from Tasks 5–9 and the WebSocket messages from Task 4.
- Produces:
  - `types.ts`: `Call`, `RunState`, `Take`, `CameraTile`, `Settings`, and `WsMessage = RunStateMsg | ProgressMsg | CallMsg` (discriminated on `type`), matching the server field for field.
  - `api.ts`: one typed function per endpoint. Each throws `ApiError(status, detail)` on non-2xx.
  - `ws.ts`: `connect(onMessage: (m: WsMessage) => void, onPreview: (cam: number, jpeg: Blob) => void) -> () => void`. It sets `binaryType = "arraybuffer"` (byte 0 read synchronously, the Blob made from `slice(1)`), reconnects with backoff (0.5 s doubling to 5 s) and, after each (re)connect, calls `api.currentRun()` so missed calls are filled in. `mergeCalls(existing, incoming) -> Call[]` keeps one call per `(run_id, event)`.
  - `layout.ts`: `gridSlots(cams: CameraTile[]) -> {row: number, col: number, colSpan: number, cam: CameraTile | null}[]` laid out by position as in Global Constraints. A position with no camera gives `cam: null`.
  - The top bar: tabs Cameras · Calibrate · Live · History (in-app state, no router library), a take picker (`GET /api/takes`), the Singles / Doubles switch (`PUT /api/settings`, disabled while running) with "take: <take_mode>" beside it (spec §9), and the run state.

- [ ] **Step 1: Failing tests** (Vitest):
  - `gridSlots places positions in four rows` (the `BASELINE_FAR` slot is row 1 with colSpan 2, `NET_NEAR_RIGHT` is row 3 col 2);
  - `gridSlots keeps empty slot for missing camera`;
  - `ws parses binary preview header` (the first byte is the camera id);
  - `mergeCalls drops duplicates by run and event`;
  - `TopBar shows the take's own mode`;
  - `TopBar disables mode switch while running`.
- [ ] **Step 2: Run** `cd app/web && npm test`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `npm test && npm run build`. Expected: PASS, no type errors, `app/web/dist/index.html` exists.
- [ ] **Step 5: Commit** `feat(web): Vite React-TS scaffold, typed API and WebSocket clients`.

### Task 11: Cameras screen

**Files:** Create `app/web/src/screens/Cameras.tsx` and `Cameras.test.tsx`.

**Interfaces:**
- Consumes: `gridSlots`, `api.cameras`, `api.discover`, previews from `ws.ts`.
- Produces:
  - Tiles laid out by `gridSlots`. Each tile shows position and id, has-video / offline, fps, calibrated or not (with RMS).
  - The image is the live preview while running (object URL from the newest Blob; revoke the previous one), otherwise `/api/cameras/{id}/frame?take=…`.
  - Grey tile for `cam: null` or `has_video: false`. Clicking a tile opens it large.
  - A *Find cameras* button shows the discovery result per camera.

- [ ] **Step 1: Failing tests:** `renders six tiles in court layout`; `offline tile is grey`; `find cameras shows availability` (mocked `api.discover`).
- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run** `npm test && npm run build`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(web): Cameras screen`.

### Task 12: Calibrate screen

**Files:** Create `app/web/src/screens/Calibrate.tsx` and `Calibrate.test.tsx`.

**Interfaces:**
- Consumes: the Task 8 endpoints.
- Produces: the same flow as `calibrate_court.py`'s page:
  - a camera picker and a frame number box;
  - a list of points and lines, with done ones marked;
  - select a name, then click the image to place it: image coordinates are scaled to natural pixels;
  - right-click a marker to delete it; Undo removes the last click on the selected line;
  - *Fit* shows RMS and flags, plus the overlay image;
  - a zoom loupe under the cursor;
  - one item at a time, like the tool: after a point is placed the selection advances to the next unplaced point; *Skip* moves on without placing; changing the frame asks for confirmation because it clears that camera's clicks (as `calibrate_court.py` does).

  Controls are disabled while a run is active. An API error shows its `detail` text.

- [ ] **Step 1: Failing tests:** `click sends natural-pixel coordinates` (jsdom has no layout: stub the image's `getBoundingClientRect`, `naturalWidth` and `width` so it is displayed at half size; a click at (100, 50) posts u=200, v=100); `placing a point advances the selection`; `skip moves on without posting`; `fit shows rms`; `disabled while running`.
- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run** `npm test && npm run build`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(web): Calibrate screen`.

### Task 13: Live screen

**Files:** Create `app/web/src/screens/Live.tsx`, `app/web/src/components/CourtMap.tsx` and `Live.test.tsx`.

**Interfaces:**
- Consumes: `api.startRun`, `api.stopRun`, `api.currentRun`, `ws.ts` messages, the still endpoint.
- Produces:
  - Start (with a source picker: cached detections / run detector) and Stop; a progress bar with take time.
  - `CourtMap`: an SVG of the doubles court, metres to pixels, with a dot per call (IN green, OUT red).
  - A call list, newest first, showing time, half, call, distance and delay.
  - The newest call flashes large and is spoken with `speechSynthesis.speak(new SpeechSynthesisUtterance("Out" | "In"))`; it isn't spoken when rejected. (Browsers allow speech only after a click in that tab; a tab that never clicked stays silent. The Start button counts.)
  - Rejected calls are hidden unless "show rejected" is ticked. Clicking a call shows its still.
  - An API 409 or 422 shows the server's `detail`.

- [ ] **Step 1: Failing tests:** `call message adds a dot and a list row`; `rejected call hidden until toggled`; `out call is spoken, rejected is not` (mock `speechSynthesis`); `start error shows detail`.
- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run** `npm test && npm run build`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(web): Live screen`.

### Task 14: History screen

**Files:** Create `app/web/src/screens/History.tsx` and `History.test.tsx`.

**Interfaces:**
- Consumes: `api.runs`, `api.run(id)`, `CourtMap`, the still endpoint.
- Produces:
  - A table of runs: when, take, singles / doubles, source, status, calls. Runs whose `mode` differs from their `take_mode` are marked ("doubles, take says singles"), spec §9.
  - Opening one shows its `CourtMap` and call list, reusing Live's list component with the same "show rejected" toggle.

- [ ] **Step 1: Failing tests:** `lists runs newest first`; `opening a run shows its calls`; `marks a run whose mode differs from the take`.
- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run** `npm test && npm run build`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(web): History screen`.

### Task 15: End-to-end check on a real take, docs

**Files:**
- Create: `app/README.md` (how to install, build, run, and open from the MacBook)
- Modify: `docs/roadmap.md` (Part 2 done; next is Part 3), `docs/architecture.md` (one section pointing to the design doc)

- [ ] **Step 1: Same calls as the terminal.** Build the web app and start `python -m lineapp --db <workspace>/e2e.db --speed 0`. Through the API, select take `2026-09-15/11-05-57` with singles and start a run with `source=cache`, then wait for `run_state` `done`. Run `replay_take.py 2026-09-15/11-05-57 --mode singles --quiet`. Compare the run's calls from `GET /api/runs/{id}` with `analysis/replay/calls.csv`: the same events, `t_s * fps == t`, half, call and signed distance (to 1e-9). Expected: identical, 0 differences.
- [ ] **Step 2: Real-time smoke.** Restart without `--speed 0`, open `http://<tailscale ip>:8100` from a browser (Chrome DevTools MCP is available), and check over about 60 s of play:
  - the tiles show moving previews;
  - calls appear and are spoken;
  - Stop works;
  - the run shows in History;
  - transport delay (spec §6b target < 200 ms): compare a server-side emit timestamp (log it) with the browser's receive time for a few calls; record the rough figure.

  Record what was observed in the ledger.
- [ ] **Step 3: Write** `app/README.md` and update the docs.
- [ ] **Step 4: Run** both test suites and `npm run build`. Expected: all pass.
- [ ] **Step 5: Commit** `docs(app): how to run the operator app; roadmap`.
