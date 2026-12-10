# Operator App — Architecture and Decisions

Status: **approved by the user 2026-12-09.** Part 1 (cleanup) and Part 2 (the app on recorded
takes) are built and merged (2026-12-10). Next is Part 3: the serve rule (section 6) and the
Match / Practice switch. Current status and order of work: `docs/roadmap.md`.

## 1. Intent

One app for running the line caller, used from a browser on the GPU machine itself or from a
MacBook on the local network / Tailscale. It replaces the separate tools used so far
(`main.py` pygame viewer, the status page, `calibrate_court.py`, `replay_take.py`).

It does:
- camera discovery and health;
- a grid of every camera's stream;
- court calibration by clicking points and lines, like `calibrate_court.py`;
- a singles / doubles switch;
- running the system and showing each bounce's IN / OUT call as it happens;
- serve detection: with no rally in progress, the next bounce is a serve and is judged against
  the service box diagonally opposite the server.

Second purpose: the user is preparing for a job interview (FastAPI, async Python, pytest,
React, TypeScript). Technical choices lean towards those tools where they also suit the app.

## 2. Goals, non-goals

**Goals (first version)**
- Everything runs on recorded takes, played back at real-time speed as if they were cameras.
- Calls match `replay_take.py` on the same take (same engine, same settings).
- Usable from the MacBook over Tailscale: previews stay smooth, calls arrive within ~1 s.

**Non-goals (for now)**
- Live camera speed. The detector runs at ~0.33× real time for six cameras on this machine; making
  live runs keep up is the roadmap's speed-benchmark step, done later.
- Lets. Professional systems use a net sensor for these, not cameras.
- Logins / user accounts. The app is only reachable on the home network and Tailscale.
- A public or cloud deployment.

**Anti-goals** (would make it a failure even if it works)
- A slow browser connection slowing down or dropping calls.
- A second copy of the line-calling logic that can drift from the offline pipeline.

## 3. Architecture

```
 Browser (React + TypeScript SPA, built by Vite)
   │  REST (JSON)            WebSocket /ws
   │  settings, calibration,  calls, run state,
   │  start/stop             preview frames
   ▼
 FastAPI app (one Python process on the GPU machine)
   ├── routers: cameras · calibration · settings · runs · history
   ├── RunManager  ── owns one worker thread ──►  Source ─► Detector ─► Replay engine ─► calls
   │      (state: idle / running / stopping / error)    │                    │
   │                                                   └─ preview frames    └─ ServeJudge
   ├── Broadcaster: asyncio queue → every open WebSocket
   ├── DiscoveryService (wraps camera_discovery.py)
   ├── CalibrationService (wraps calibration.py / court.py)
   └── Store: SQLite via SQLAlchemy (runs, calls)
```

**Source** is one interface with two implementations:
- `RecordingSource`: reads a take's six videos and paces them at real-time speed (first version);
- `CameraSource`: the live streams via `stream_receiver.py` (later, after the speed work).

**Detector + Replay engine** are the existing `ball_detector`, `stream_motion`, `stream_rallies`,
`bounce_2d.TrackLinker` and `replay.Replay`. The app calls them; it adds no line-calling logic of
its own, except the serve rule (section 6), which goes into the engine so offline and replay get
it too.

## 4. Decisions and why

| # | Decision | Why | Alternatives rejected | Study link |
|---|---|---|---|---|
| D1 | **Web app served from the GPU machine** | Usable both on the machine and from the MacBook with no install; the existing tools are already web pages. | Extending the pygame viewer (needs remote desktop, laggy with six video tiles; calibration clicking would be rebuilt in pygame). A Qt desktop app (same remote problem, most new code). | — |
| D2 | **FastAPI** for the server | Pushes calls to the browser over WebSockets; checks requests with Pydantic models; dependency injection makes routes easy to test. Python's built-in `http.server`, used by today's tools, is fine for one-off pages but clumsy for a long-running app. | `http.server` (no WebSockets, manual routing and validation). Flask (no native async/WebSockets). | Day 2 |
| D3 | **React + TypeScript SPA, built with Vite** | One page that switches between screens without reloading; typed messages between server and browser; matches the study plan's frontend modules. FastAPI serves the built files, so it is still one program to run. | Plain HTML/JS (smaller, but no practice value). Next.js (server rendering does nothing for a single-user tool on a home network, and it is a second server). | Modules 2–3 |
| D4 | **One run at a time, on a worker thread owned by a `RunManager`** | A run is long and blocks (video decoding, YOLO on the GPU). It must not run inside `async def` or every request freezes. A thread is enough because OpenCV and PyTorch release Python's global lock while they work. One GPU means one run: a second start gets **409 Conflict**. | FastAPI `BackgroundTasks` (for short after-response jobs; cannot stop, report progress or stop a second start). Celery/RQ + Redis (an extra service and process; frames would cross processes; retrying a live run is meaningless). A separate process (only if the thread proves too slow). | Days 3, 5 |
| D5 | **Thread → event loop via `loop.call_soon_threadsafe` into an `asyncio.Queue`**; a broadcaster task sends to every WebSocket | The worker thread may not touch the event loop directly; this is the safe hand-over. | Polling a shared list from the browser (adds delay, wastes requests). | Day 3 |
| D6 | **Calls never dropped; preview frames dropped when a client lags** | A slow MacBook link must not slow the run or lose a call. Each client has a small preview buffer that keeps only the newest frame; calls go through an unbounded queue. | One shared queue for everything (a slow client would block calls). | Day 3 |
| D7 | **WebSocket for server → browser events, REST for commands** | Calls, run state and previews are pushed as they happen. Commands (start, stop, save calibration, change settings) are ordinary requests with status codes. | Server-sent events (one-way only, fine too, but WebSockets are the more common interview topic and allow browser → server later). Everything over the WebSocket (loses status codes and easy testing). | Day 2 |
| D8 | **Previews as downscaled JPEG frames (~640 px, ~10 fps per camera)** over the WebSocket | Six full 1280×720 streams would not fit through Tailscale smoothly; the run itself still uses full frames. | Full-rate MJPEG per camera (bandwidth). WebRTC (much more complex). | — |
| D9 | **SQLite via SQLAlchemy 2.0, one Alembic migration** for runs, calls and app settings (see section 8) | A history of runs and their calls, queryable ("calls per line, per run"). SQLite needs no server on a single machine. | Postgres (a server to run, no benefit for one user). CSV files only (today's approach; fine for the pipeline, awkward for history queries). | Day 4 |
| D10 | **pytest** for new code, with `TestClient`, fixtures and a fake camera list | Tests the API without the Pis or the GPU. The existing `unittest` tests keep running under pytest unchanged. | Converting the existing tests (no gain). | Day 6 |
| D11 | **No authentication** | Only reachable on the home network and Tailscale, single user. CORS is set only for the Vite dev server during development. | Login / tokens (cost with no benefit here). | Security day (CORS only) |
| D12 | **Targeted cleanup first**: `schema.py` for the stage files, the rig read from `cameras.json` instead of `range(6)`, court drawing moved into a shared module | The app depends on exactly these three. `cameras.json` already lists each camera's id and position. | Cleaning everything first (delays the app for code it doesn't touch). | Day 1 |

## 5. Screens

Agreed in outline; details get corrected as they are built.

**Top bar (every screen):** tabs Calibrate · Live · History (the Cameras tab was merged into Live on
2026-12-10, and the app opens on Live); the source (a recorded take
for now); the **Singles / Doubles** switch; the run state.

**1. Cameras** (since 2026-12-10 the left column of the Live screen, not a tab of its own). A *Find cameras* button runs discovery. Tiles are laid out like the court seen
from above, far end at the top (user's layout; matches each camera's `position` in `cameras.json`):

```
[                 cam5  BASELINE_FAR            ]
[  cam3  NET_FAR_LEFT   ] [  cam4  NET_FAR_RIGHT  ]
[  cam1  NET_NEAR_LEFT  ] [  cam2  NET_NEAR_RIGHT ]
[                 cam0  BASELINE_NEAR           ]
```

The layout comes from the `position` field, not from camera ids, so a re-numbered rig still lands
in the right place. Each tile: preview, online / offline, frame rate, calibrated or not. A missing
camera keeps its slot as a grey "offline" tile. Clicking a tile opens it full size.

**2. Calibrate.** Same flow as `calibrate_court.py`: pick a camera; the page asks for one court
point or line at a time; click it (Undo / Skip); *Fit* draws the fitted court lines over the frame
and shows the error in pixels; *Save* writes `calibration/<date>/` exactly as today, so the offline
tools keep working.

**3. Live.** Camera tiles (screen 1) on the left; court map, call list and bounce picture on the right,
wrapping under the tiles on a narrow window. Start / Stop, progress through the take, the Match / Practice switch (if wanted).
A court map with a dot per bounce (IN green, OUT red); a list of calls with serves marked. Each
call flashes large and is announced, by the browser's voice or by local sound clips (Speech /
Clips switch in the top bar, built 2026-12-10; see `app/README.md`). Clicking a call shows a still of the
bounce with the court lines drawn on, from the best camera. Rejected events are hidden behind a
"show rejected" toggle.

**4. History.** Past runs (when, take, singles / doubles, number of calls); opening one shows its
calls and court map. Backed by the SQLite store.

During a run, calibration and the singles / doubles switch are locked.

## 6. Serve rule (agreed in conversation)

- The engine always knows whether a rally is in progress.
- No rally in progress: the next hit + bounce is a **serve**. It is judged against the service
  box diagonally opposite the server; the box is the same in singles and doubles.
- Server's side (deuce = right, ad = left) comes from where the ball's movement started: which side
  of the centre line, at which end. To be checked on recorded serves first, because the ball is
  ~2.5–3 m up at that moment and the court mapping assumes the ground.
- A fault ends the point quickly, so a second serve is also judged as a serve.
- Only the first bounce of a rally is a serve; the rest use the singles / doubles lines.
- **Faults (user chose option a):** with no rally in progress, the first fast ball's bounce is
  judged as a serve at once, without waiting for the rally to be confirmed (≥ 1.5 s). Otherwise a
  lone fault is discarded with its short "rally" and never called. Risk: false serve calls from a
  ball bounced before serving or fed back across; the fast-ball check should remove most. The
  change is in the engine, so offline and replay both get it, and the three labelled takes are
  re-scored afterwards.
- **Match / Practice switch (agreed):** on the Live screen. In *Practice*, no bounce is treated as
  a serve; every bounce uses the singles / doubles lines. In *Match*, the serve rule applies. Stored
  like Singles / Doubles (section 8).

## 6b. Builder's calls (settled after the builder check; marked as the builder's, not the user's)

- **Detections during playback.** `RecordingSource` reads the take's cached
  `analysis/detections.csv` (made by `process_take.py`) and paces it to real time; the videos are
  decoded only for previews and stills. This is what "match `replay_take.py`" is tested against
  (its default `--source cache`). A *Run detector* option runs the detector live instead; the run
  then goes at whatever speed the GPU manages (~0.33× today) and the clock shows that. A take with
  no cached detections asks to run `process_take.py` first.
- **"Within ~1 s" means transport:** engine emit → call shown in the browser in under 200 ms on
  Tailscale. The engine's own delay stays as measured (median ~1.1 s mid-rally, ~2 s for a rally's
  first event) and is shown per call.
- **Singles / Doubles (user's idea: keep it in SQLite).** The current choice lives in a
  `settings` table, and every run records the mode it used in its `runs` row, so History shows how
  each run was judged. A new take starts from its `match.json` when one exists. The switch does not
  write `match.json`: the offline tools keep reading that file and never depend on the database.
  App calls match `replay_take.py --mode <same mode>`.
- **Halves from position, not id** (part of D12): `court.half_of_camera` reads the camera's
  `position` (`*_NEAR*` = near) instead of `id < 3`. Calibration files stay keyed by id.
- **Serve side fallback:** if side-from-start-point proves unreliable on recorded serves, the Live
  screen gets a Deuce / Ad toggle the operator sets before each point.
- **Order:** cleanup → app on recordings → serve rule → speed work. The serve rule is not in the
  first app version.

- **Rig source:** camera positions always come from `cameras.json`. Take `2026-09-15/09-20-36`
  is excluded entirely (a room test with wrong file names, not a court recording); the app's take
  list skips takes whose `take.json` has `"excluded": true` (section 9).

## 7. Left to decide

- Order of work: cleanup → app on recordings → serve rule → speed work (agreed; the first two
  are done).

## 8. SQLite versus `match.json`: who reads what, and why

**The rule:** files describe *a take*; the database describes *the app's use of takes*. The
offline pipeline only ever reads files. Only the app reads and writes the database.

| Data | Where | Read by | Written by |
|---|---|---|---|
| A take's default mode (singles / doubles) | `recordings/<take>/match.json` | `process_take`, `call_lines`, `replay_take`, `run_eval`, `review_calls`; the app, once, as the starting value for a take it has never run | The user, by hand (as today) |
| Camera moves | `recordings/<take>/camera_moves.json` | Offline pipeline and app | The user, by hand |
| Calibration | `calibration/<date>/cam<N>.json` | Offline pipeline and app | `calibrate_court.py` and the app's Calibrate screen |
| Rig (camera id → position) | `cameras.json` | App and offline pipeline | The user, by hand |
| Current Singles / Doubles and Match / Practice choice | SQLite `settings` table | App only (the switches, and each new run) | App switches |
| Each run: take, start / end time, mode, match / practice, source (cache / detector), engine version | SQLite `runs` table | App only (History, Live) | App, when a run starts and ends |
| Each call made during a run, with its delay | SQLite `calls` table | App only (History, Live) | App, as calls arrive |
| Labels and scores | `eval/bounces.json`, `eval/report.md` | Scoring tools | Review page, `run_eval.py` |

**Why not put the mode only in SQLite**
- The offline pipeline is run from the command line, on this machine or the MacBook, often without
  the app. Making it open the app's database would tie every batch tool and test to the app.
- `match.json` sits next to the take's videos, so a take copied to another machine carries its own
  setting. The database stays on this machine.
- The scores in `eval/report.md` were computed with each take's `match.json`; they must stay
  reproducible no matter what the app's switch says.

**Why not write the app's switch back into `match.json`**
- The switch is "how I want to judge this run", not a fact about the take. Trying doubles on a
  singles take should not silently change what the offline tools and the scores use.
- Two writers to one file (the user by hand, the app) invite surprises; one writer each is simpler.

**Why SQLite for the app side at all**
- Each run keeps the exact settings it was judged with, so History can always explain a call
  ("this run was doubles, practice, cached detections"), even after the switches change.
- Questions like "calls per line, per run" or "how often were serves faults" are single SQL
  queries.
- The settings survive a server restart, and the app has one place to load them from.

**The cost:** the app's mode can differ from a take's `match.json`. That is intended; each run
records its mode, and comparing the app with the offline output uses
`replay_take.py --mode <the run's mode>`.


## 9. Review of the files / SQLite split (2026-12-09)

**Verdict: keep the split** (confirmed by the user 2026-12-09). The test is "if `app.db` were
deleted, would anything about the recordings be lost?" — it must not be. Files hold facts about a
recording; SQLite holds what the app did with it. This protects two things: the command-line tools
and tests run without the app or its database, and the scores stay reproducible because the app
never writes a take's file. (Portability to the MacBook was dropped as a reason: the app and the
processing run on the GPU machine, the MacBook only opens the browser, and `recordings/` is not in
git. Nor is refactor cost the reason: all reads go through `match_settings.py`, so moving to SQLite
would be about a day; the cost would be the database and the folders drifting out of sync — orphan
rows for deleted takes, new takes with no row — and every tool and test needing a database.)

**Weak spots found, and what to do about each**

| Weak spot | Risk | Fix |
|---|---|---|
| Two values for "mode": the take's file and the app's switch | You look at a doubles run and forget the take was played as singles | The Live screen shows the take's mode beside the switch ("take: singles"), and runs that differ from it are marked in History |
| Per-take facts are spread over several small files (`match.json`, `camera_moves.json`, and the planned `recordings/excluded.txt`) | Harder to see everything known about a take; each new fact needs a new file and a new loader | **One `take.json` per take** (below) |
| `excluded.txt` is a list kept outside the takes | Breaks the rule (it describes a take but doesn't travel with it) | Becomes `"excluded"` inside `take.json` |
| `app.db` exists on this machine only | Losing it loses run history (not calls you can't regenerate: any run can be replayed from its take) | Acceptable; back it up with the repo's other data if wanted |
| Calibration written by the app | Two writers (app and `calibrate_court.py`) | Acceptable: both go through `save_calibration`, which replaces the file in one step; one is used at a time |

**Rejected alternative: everything in SQLite, files exported on demand.** One store, easy
queries, but every command-line tool and test would need the database, rows and folders can drift
apart, and an export step could be forgotten, leaving the scores computed from a stale file.

**Proposed: one `take.json` per take**, replacing `match.json` and `camera_moves.json`:

```json
{
  "mode": "singles",
  "camera_moves": {"0": 1100},
  "excluded": false,
  "note": ""
}
```

- Every key is optional; a missing key means today's default (singles, no moves, not excluded).
- Calibration (`calibration/<date>/`) and `cameras.json` stay separate: they are shared by every
  take of a session or by the whole rig, not facts about one take.
- All reading already goes through `match_settings.py` (`load_mode`, `load_camera_moves`), so the
  change is one loader, a one-time migration of the existing files, and `process_take`'s staleness
  check. The existing files are converted once (`tools/migrate_take_json.py`); afterwards only
  `take.json` is read, and a take still holding an old `match.json` / `camera_moves.json` is an
  error naming the migration tool (never silently ignored, which would mean a wrong mode).
- Implemented as Task 5 of `docs/superpowers/plans/2026-12-09-app-cleanup.md`.
- Writes replace the whole file in one step (write a temp file, then rename) and keep keys they
  didn't change.
