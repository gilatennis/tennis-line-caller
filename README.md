# Tennis Line Caller

Multi-camera tennis line-calling system. Six global-shutter Pi cameras stream
H264 over RTP to a central computer running YOLO26s ball detection with
Kalman tracking. Detection overlay rendered live; sessions recorded to disk
for offline analysis.

## Hardware

- 6× Raspberry Pi Zero 2 W + OV9281 global shutter, monochrome
  (sensor 90fps; streamed at 60fps by `cameras_cpp`)
- Central computer: AMD RX 6700 XT (ROCm 6.3), Python 3.11
- Court topology: see `docs/camera-positions.md`

## Implemented Features

### 1. Camera Discovery

Auto-discovers Pi cameras on the LAN, pings them, exposes `CameraInfo`
records. Periodic background re-discovery when idle. Wired in
`processing/camera_discovery.py`, with UDP ping in `processing/camera_controller.py`.

### 2. Multi-Camera Streaming

Pi cameras → RTP/H264 → central decode. Live mode and simulation
mode (video file playback, see `processing/simulation.py`). One receiver per
camera, frame queue with backpressure. Files: `processing/stream_receiver.py`.

Camera programs:
- **`cameras_cpp/` (current)** — C++ libcamera app, uvgRTP sender,
  1280×720 @ **60fps**, 5 Mbps (Pi Zero 2 W hardware encoder can't do 90fps).
- `cameras/` (legacy) — C + GStreamer `libcamerasrc`, 90fps.

### 2a. Cross-Camera Synchronization

Each camera stamps every frame with its sensor capture time (`capture_ns`,
realtime clock) in an H.264 SEI NAL. The central machine runs an SNTP server
(`processing/ntp_server.py`) that the Pis' timesyncd follow. The receiver
extracts `capture_ns` (`processing/sei_timestamp.py`) and
`processing/synchronizer.py` builds one-frame-per-camera groups for the same
instant (strategies: eager-latest, median-target, timestamp-grid). Details:
`docs/frame-accurate-sync.md`.

### 3. Dynamic Camera Gain & Exposure

Runtime control of `analogue-gain` (1.0–15.5) and `exposure-time`
(29–11000 µs) via UDP or keyboard without restarting the pipeline. Both
properties applied immediately by the OV9281 sensor.

| Command           | Range          | Example          |
|-------------------|----------------|------------------|
| `gain=<float>`    | 1.0–15.5       | `gain=4.0`       |
| `exposure=<int>`  | 29–11000 (µs)  | `exposure=800`   |

Files: `cameras/src/app/app.c` (setters), `cameras/src/input/udp.c`,
`cameras/src/input/keyboard.c` (parsers).

> ⚠️ Legacy C app only. `cameras_cpp/` does not implement `gain=` /
> `exposure=` yet (see `cameras_cpp/src/command_listener.cpp`).

### 4. Tennis Ball Detection (YOLO26s)

Detects tennis balls at 1280×1280 on nearside court views. Trained on
Ultralytics Cloud on 2,229 labeled frames, 1 class (`tennis-ball`).

| Metric    | Value |
|-----------|-------|
| mAP@50    | 0.938 |
| mAP@50-95 | 0.626 |
| Precision | 0.915 |
| Recall    | 0.832 |

Inference latency on RX 6700 XT (ROCm 6.3, 100 runs): **19.86 ms mean,
20.68 ms p95** at imgsz=1280. Full detail: `models/ball_detection/README.md`.

### 5. Kalman Filter Tracking

Smooths YOLO detections across frames, eliminates bbox flicker, predicts
through missed rounds in the round-robin detector. Per-camera 4-state KF
(cx, cy, vx, vy), IoU-based data association, track lifecycle
(tentative → confirmed → coasting → deleted). Files:
`processing/ball_tracker.py`. CLI flag: `--track`.

### 6. Recording + Playback

Records all 6 streams to per-camera MP4 files, driven by synchronized
groups: frame *N* in every camera's file is the same instant (missing
camera → black frame). Frame-accurate playback
controls: step forward/back, pause, resume. Files: `processing/recorder.py`,
`processing/display_manager.py`. Test tool for ball detection on recorded
video: `processing/scripts/test_ball_detection.py`.

### 7. CLI + Display

Keyboard controls (play/stop/step/quit), UDP remote control, live detection
overlay with bounding boxes and track IDs. Toggle detection mid-stream with
`b` (ball detector on/off). Files: `processing/main.py`,
`processing/command_handler.py`, `processing/app_state.py`.

## Active Plans

**Start here: `docs/roadmap.md`** — goals (cross-camera tracking, 3D ball
position, ≥ 70% in/out accuracy), current state, and phased plan.

Supporting plans:
1. `docs/ball-detection-retraining-v3.md` — v3 retraining: farside views,
   varied lighting, lower bg ratio, P2 head. Target: R ≥ 0.90, mAP50-95 ≥ 0.70.
   (Roadmap Phase 5.)
2. `docs/async-detector-refactor.md` — YOLO inference on a worker thread.
   (Roadmap Phase 6.)
3. `docs/cpu-pre-filter-plan.md` — CPU diff+blob pre-filter. (Roadmap
   Phase 6; scheduling to be redesigned for multi-camera.)
4. `docs/preprocessing-findings.md` — unsharp-mask results + per-camera
   confidence TODO.

## Reference Docs

- `docs/architecture.md` — system architecture
- `docs/camera-positions.md` — court camera placement + geometry
- `docs/camera-settings.md` — OV9281 sensor + GStreamer pipeline
- `docs/camera-test-log.md` — capture session log
- `docs/frame-accurate-sync.md` — SEI capture-timestamp sync (implemented)
- `docs/history/wifi-bandwidth.md`, `docs/history/encoder-ab-benchmark.md` — network + encoder benchmarks

## Setup

- `docs/pi-setup.md` — Pi camera setup: OV9281 overlay, deps, build, static IP, deployment
- `docs/pi-wifi-setup.md` — 5 GHz T2U Nano wifi setup

## History

- `docs/history/dev-log.md` — frozen development log (YOLO v1 plan, v2 retrain pipeline)
