# Tennis Electronic Line Calling – System Architecture

## 1. High-Level Architecture

Multiple low-latency edge cameras (Raspberry Pi) handle capture and transport.
A central GPU machine handles analysis and decision making.

Design principle: **low latency + selective intelligence beats brute-force processing.**

## 2. Cameras (Raspberry Pi Zero 2 W + OV9281)

`cameras_cpp/` captures 1280×720 YUV420 at **60 fps** (the sensor can do 90 fps; the Pi Zero 2 W
hardware encoder cannot stream it), with auto-exposure on: manual exposure/gain is commented out
and is open work (target 1500 µs, gain 1; `docs/camera-settings.md`). Each frame carries its sensor
capture time (`capture_ns`) in an H.264 SEI message. Frame-rate decision: `docs/roadmap.md`
("Frame rate").

## 3. Transport

RTP over UDP, H.264 at 5 Mbps per camera (~30 Mbps for six), to whichever machine sent `play`.
The two baseline cameras use 5 GHz adapters, the four net cameras 2.4 GHz (`docs/pi-setup.md`).
Pi clocks follow the central machine's SNTP server.

## 4. Central machine: live program (`linecaller/live/main.py`)

GPU: AMD Radeon RX 6700 XT (ROCm). One GStreamer receiver per camera (software `avdec_h264`),
then `synchronizer.py` groups one frame per camera for the same instant (`docs/frame-accurate-sync.md`),
the recorder writes per-camera MP4s (grid strategy: frame N is the same instant in every file),
and optionally YOLO26s detection plus a per-camera Kalman tracker. Live detection is round-robin;
YOLO on every frame of six 60 fps cameras is ≈ 7× over the GPU budget. The real-time design
(async detector, CPU pre-filter, ROI crops batched across cameras) is planned, not built:
`docs/async-detector-refactor.md`, `docs/cpu-pre-filter-plan.md`, roadmap Phase 6.

## 5. Central machine: offline line calling (`linecaller/tools/process_take.py`)

On a recorded take: detection on every frame → rallies and moving-ball cleanup → per-camera 2D
bounces (`bounce_2d.py`) → court position through per-session court calibration
(`calibration.py`) → events per court half, rejection of racket hits and air balls, IN/OUT
(`line_judge.py`) → `calls.csv`, court map, demo video. Settings follow the take's frame rate
(`timebase.py`). How to run it: `docs/line-calling.md`.

## 5b. Operator app (`app/`)

A web app for the operator: FastAPI server (`app/server`) plus a React page (`app/web`), opened from a
laptop over Tailscale. It shows camera previews, calibrates cameras, replays a recorded take through
the same engine as `replay_take.py`, and keeps a history of runs. It is not on the decision path. Design:
`docs/superpowers/specs/2026-12-09-operator-app-design.md`; how to run it: `app/README.md`.

## 5c. Code layout (central machine)

All Python on the central machine is one installable package, `linecaller/` (install once with
`pip install -e .` from the repo root; this also adds `process-take`, `replay-take`,
`calibrate-court`, `review-calls`, `run-eval`):

| Subpackage | Job |
|---|---|
| `core` | Court geometry, calibration, camera rig, frame-rate scaling, file schemas, take settings |
| `detect` | YOLO ball detector, per-camera tracker, offline detection over a take |
| `calls` | Rallies, 2D bounces, line judging, the replay engine |
| `live` | The live capture program: discovery, streams, sync, recorder, SNTP for the Pis |
| `tools` | Command-line tools (`python -m linecaller.tools.<name>`) |

Dependencies point one way: `tools` and the app → `calls` / `detect` / `live` → `core`. `core`
imports nothing above it, and nothing in `linecaller` imports the app. `tests/test_architecture.py`
fails if a change breaks this, edits `sys.path`, or works out a repo path anywhere but
`linecaller/paths.py`. The app (`app/server`) imports the package by name like any other library.

## 6. Key Design Principles

- Temporal precision > spatial precision
- Low-latency capture is sacred
- Streaming never touches the decision path
- YOLO validates events; it does not search blindly
- CPU filters cheap signals, GPU confirms complex ones

## 7. Scalability

Scales cleanly to 6+ cameras. Avoids exponential GPU growth. Adding cameras
means tuning inference rate, not rewriting architecture.

## 8. Why This Design Works for Tennis ALCS

Tennis ball motion is fast, small, predictable. Line events are temporally
sparse. Most frames do not require ML inference. Physics + timestamps matter
more than raw resolution.
