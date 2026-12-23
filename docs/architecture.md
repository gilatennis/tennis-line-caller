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

## 4. Central machine: live calling (`app/`, one court half)

GPU: AMD Radeon RX 6700 XT (ROCm). Started from the operator app's Live calling tab:

```
camera link → grid sync → every 2nd slot (30 fps) → detector → engine → calls → browser
```

1. **Camera link** (`app/server/lineapp/camera_link.py`): starts the time server, finds the Pis, sends
   `play`, and runs one GStreamer receiver per camera (software `avdec_h264`). While running it follows the
   Pi clocks, leaves out a camera whose clock is off, and sends `play` again to one that went silent.
2. **Grid sync** (`linecaller/live/synchronizer.py`): one frame per camera for the same 1/60 s slot
   (`docs/frame-accurate-sync.md`).
3. **Live source** (`linecaller/calls/live_source.py`): keeps every 2nd slot, the 30 fps the engine was
   tuned at. When the detector falls behind, only the newest slot is searched and the others reach the
   engine as frames with no ball, so the delay cannot grow.
4. **Detector** (`live_ball_finder` in `linecaller/speed/batch_detector.py`): YOLO26s on the half's full
   frames in one call, 1280 px, fp16, replayed as a GPU graph.
5. **Engine** (`linecaller/calls/replay.py`): the same one replay uses. It takes ball positions frame by
   frame and announces each call about 1.2 s (median) after the bounce.

Every run saves what its engine saw in `app/server/live-runs/<run_id>/`, so it can be checked later.

Limits: one half at a time, because one half's three cameras already use the whole detector budget
(about 29 of the 30 frame sets per second needed). Tested with fake Pis on recorded takes, **not yet run
on the real Pis**. Status and figures: `docs/roadmap.md`.

## 4b. Central machine: recording (`linecaller/live/main.py`)

Each receiver saves its camera's H.264 as received to `<take>/raw/`, with the exact `capture_ns` of every
frame; nothing is decoded or re-encoded. After stop, `linecaller/tools/align_take.py` runs in the
background and writes the aligned `camera_*.mp4` files, where frame N is the same instant in every file.

`main.py` also shows the streams, with optional round-robin detection and per-camera tracking (`--track`);
that view makes no line calls. Recording and live calling never run together: both need the same stream
ports. The plan is to move recording into the app and retire `main.py` (`docs/roadmap.md`).

## 5. Central machine: offline line calling (`linecaller/tools/process_take.py`)

On a recorded take: detection on every frame → rallies and moving-ball cleanup → per-camera 2D
bounces (`bounce_2d.py`) → court position through per-session court calibration
(`calibration.py`) → events per court half, rejection of racket hits and air balls, IN/OUT
(`line_judge.py`) → `calls.csv`, court map, demo video. Settings follow the take's frame rate
(`timebase.py`). How to run it: `docs/line-calling.md`.

## 5b. Operator app (`app/`)

A web app for the operator: FastAPI server (`app/server`) plus a React page (`app/web`), opened from a
laptop over Tailscale. It finds the cameras, runs live calling (section 4), calibrates cameras,
replays a recorded take through the same engine as `replay_take.py`, and keeps a history of runs. Design:
`docs/superpowers/specs/2026-12-09-operator-app-design.md`; how to run it: `app/README.md`.

## 5c. Code layout (central machine)

All Python on the central machine is one installable package, `linecaller/` (install once with
`pip install -e .` from the repo root; this also adds `process-take`, `replay-take`,
`calibrate-court`, `review-calls`, `run-eval`):

| Subpackage | Job |
|---|---|
| `core` | Court geometry, calibration, camera rig, frame-rate scaling, file schemas, take settings |
| `detect` | YOLO ball detector, per-camera tracker, offline detection over a take |
| `calls` | Rallies, 2D bounces, line judging, the replay and live engine |
| `speed` | Batched GPU detector (used by live calling) and the crop-search experiments |
| `live` | Camera side: discovery, streams, sync, recorder, SNTP for the Pis, and `main.py` |
| `tools` | Command-line tools (`python -m linecaller.tools.<name>`) |

Dependencies point one way: `tools` and the app → `calls` / `detect` / `live` / `speed` → `core`. `core`
imports nothing above it, and nothing in `linecaller` imports the app. `tests/test_architecture.py`
fails if a change breaks this, edits `sys.path`, or works out a repo path anywhere but
`linecaller/paths.py`. The app (`app/server`) imports the package by name like any other library.

## 6. Key Design Principles

- Temporal precision > spatial precision
- Low-latency capture is sacred
- Streaming never touches the decision path
- Live and replay share one engine, so recorded takes test the live calls
- When the detector is behind, skip frames; never build up delay

## 7. Scalability

The detector is the limit. All six cameras at full frame run at about 21 frame sets per second on this
GPU. Searching small crops is faster but misses too many balls (`docs/speed-benchmark.md`). Calling both
halves at once needs a faster detector or a second GPU.

## 8. Why This Design Works for Tennis ALCS

Tennis ball motion is fast, small, predictable. Line events are temporally
sparse. Physics + timestamps matter more than raw resolution.
