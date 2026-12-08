# Tennis Line Caller

Electronic line calling for tennis. Six global-shutter Pi cameras stream H.264 over RTP to
a central computer, which records synchronized video, detects the ball (YOLO26s), finds
bounces and calls IN or OUT. Today line calling runs offline on recorded takes; live calling
is the next goal. Status and plan: [`docs/roadmap.md`](docs/roadmap.md).

## Hardware

- 6× Raspberry Pi Zero 2 W + OV9281 mono global-shutter sensor, streamed at 1280×720,
  60 fps by `cameras_cpp/`. Lenses: 135° on the baseline cameras (0 and 5), 90° on the
  four net cameras (1–4). Placement: [`docs/camera-positions.md`](docs/camera-positions.md).
- Central computer: AMD RX 6700 XT (ROCm 6.3), Python 3.11
  (`~/.pyenv/versions/tennis-analysis-env`).

## Quick start

```bash
PY=~/.pyenv/versions/tennis-analysis-env/bin/python

# 1. Record: discover the Pis, stream, press `c` to start/stop recording
$PY processing/main.py --sync-strategy grid
#    → recordings/<date>/<time>/camera_<id>_<position>.mp4

# 2. Calibrate the court once per session (click court points per camera)
$PY processing/tools/calibrate_court.py <date>/<time>

# 3. Detect, find bounces, call IN/OUT, render a demo video
$PY processing/tools/process_take.py <date>/<time>

# 4. Check the calls by eye and label them (http://localhost:8092)
$PY processing/tools/review_calls.py <date>/<time>

# 5. Score against your labels
$PY eval/run_eval.py --session <date> --out eval/report.md
```

Details for steps 2–5: [`docs/line-calling.md`](docs/line-calling.md). Replay a recording
through the live program: `$PY processing/main.py --simulate --session-date <date>
--session-time <time> --track`.

## Repository

| Folder | What |
|---|---|
| `cameras_cpp/` | Pi camera app (C++, libcamera, hardware H.264, uvgRTP) |
| `cameras/` | Legacy C + GStreamer camera app (only it has gain/exposure control) |
| `processing/` | Central program: receive, sync, record, detect, track ([`processing/README.md`](processing/README.md)); `processing/tools/` holds the offline line-calling pipeline |
| `eval/` | Labels (`bounces.json`), scorer, report |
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
