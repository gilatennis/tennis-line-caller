# Tennis Line Caller

Electronic line calling for tennis. Six global-shutter Pi cameras stream H.264 over RTP to
a central computer, which records synchronized video, detects the ball (YOLO26s), finds
bounces and calls IN or OUT. Line calling runs on recorded takes, and live on one court half
from the operator app (tested with simulated cameras, not yet with the real Pis). Status and plan: [`docs/roadmap.md`](docs/roadmap.md).

## Hardware

- 6× Raspberry Pi Zero 2 W + OV9281 mono global-shutter sensor, streamed at 1280×720,
  60 fps by `cameras_cpp/`. Lenses: 135° on the baseline cameras (0 and 5), 90° on the
  four net cameras (1–4). Placement: [`docs/camera-positions.md`](docs/camera-positions.md).
- Central computer: AMD RX 6700 XT (ROCm 6.3), Python 3.11
  (`~/.pyenv/versions/tennis-analysis-env`).

## Quick start

```bash
PY=~/.pyenv/versions/tennis-analysis-env/bin/python
$PY -m pip install -e ".[live]"   # once: the linecaller package, its live extras and short commands (process-take, ...)

# 1. Record: discover the Pis, stream, press `c` to start/stop recording
$PY -m linecaller.live.main
#    → recordings/<date>/<time>/raw/, then aligned camera_<id>_<position>.mp4 in the background after stop

# 2. Calibrate the court once per session (click court points per camera)
$PY -m linecaller.tools.calibrate_court <date>/<time>

# 3. Detect, find bounces, call IN/OUT, render a demo video
$PY -m linecaller.tools.process_take <date>/<time>

# 4. Check the calls by eye and label them (http://localhost:8092)
$PY -m linecaller.tools.review_calls <date>/<time>

# 5. Score against your labels
$PY -m linecaller.tools.run_eval --session <date> --out eval/report.md
```

**Operator app** (live calling, replay, calibration in the browser): build and start it as in
[`app/README.md`](app/README.md), then open `http://<this machine>:8100`. Quit `linecaller.live.main`
before live calling: only one program can receive the camera streams.

Details for steps 2–5: [`docs/line-calling.md`](docs/line-calling.md). Replay a recording
through the live program: `$PY -m linecaller.live.main --simulate --session-date <date>
--session-time <time> --track`.

## Repository

| Folder | What |
|---|---|
| `cameras_cpp/` | Pi camera app (C++, libcamera, hardware H.264, uvgRTP) |
| `cameras/` | Legacy C + GStreamer camera app (only it has gain/exposure control) |
| `linecaller/` | Python package: line calling (`core`, `detect`, `calls`), camera streams and recording (`live`), the fast detector (`speed`), command-line tools (`tools`) ([`linecaller/README.md`](linecaller/README.md)) |
| `tests/` | Tests for `linecaller` (`pytest` from the repo root) |
| `app/` | Operator app, including live calling: FastAPI server (`app/server`) and React UI (`app/web`) |
| `eval/` | Labels (`bounces.json`) and the score report; the scorer is `linecaller/tools/run_eval.py` |
| `calibration/` | Court calibration per session |
| `models/ball_detection/` | YOLO model, training scripts ([model card](models/ball_detection/README.md)) |
| `scripts/` | Deploy scripts, `check_docs.sh` |

## Docs

- **Start here:** [`docs/roadmap.md`](docs/roadmap.md) (status, next steps, risks) and
  [`docs/line-calling.md`](docs/line-calling.md) (run, review, label, score).
- **System:** [`architecture.md`](docs/architecture.md),
  [`frame-accurate-sync.md`](docs/frame-accurate-sync.md) (how frames from six cameras are
  matched), [`architecture-review-2026-12-08.md`](docs/architecture-review-2026-12-08.md).
- **Setup:** [`pi-setup.md`](docs/pi-setup.md) (Pi, deploy, discovery),
  [`pi-wifi-setup.md`](docs/pi-wifi-setup.md), [`camera-positions.md`](docs/camera-positions.md),
  [`camera-settings.md`](docs/camera-settings.md) (sensor, exposure, gain).
- **Plans not started:** [`ball-detection-retraining-v3.md`](docs/ball-detection-retraining-v3.md),
  [`async-detector-refactor.md`](docs/async-detector-refactor.md),
  [`cpu-pre-filter-plan.md`](docs/cpu-pre-filter-plan.md).
- **Findings:** [`preprocessing-findings.md`](docs/preprocessing-findings.md),
  [`camera-test-log.md`](docs/camera-test-log.md),
  [training best practices](models/ball_detection/TRAINING_BEST_PRACTICES.md).
- **History** (frozen): `docs/history/` and the executed plans in `docs/superpowers/`.

`scripts/check_docs.sh` checks that every doc path named in docs and code exists.
