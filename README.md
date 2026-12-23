# Tennis Line Caller

Electronic line calling for tennis. Six global-shutter Pi cameras stream H.264 over RTP to
a central computer, which records synchronized video, detects the ball (YOLO26s), finds
bounces and calls IN or OUT. Line calling runs on recorded takes, and live on one court half
from the operator app (streaming works with the real cameras; calls are not yet tested on a real court). Status and plan: [`docs/roadmap.md`](docs/roadmap.md).

## Hardware

- 6× Raspberry Pi Zero 2 W + OV9281 mono global-shutter sensor, streamed at 1280×720,
  60 fps by `cameras_cpp/`. Lenses: 135° on the baseline cameras (0 and 5), 90° on the
  four net cameras (1–4). Placement: [`docs/camera-positions.md`](docs/camera-positions.md).
- Central computer: AMD RX 6700 XT (ROCm 6.3), Python 3.11
  (`~/.pyenv/versions/tennis-analysis-env`).

## Run the web app

```bash
cd app/server
~/.pyenv/versions/tennis-analysis-env/bin/python -m lineapp
```

Open <http://localhost:8100>. Press `Ctrl-C` in the terminal to stop the app. No internet is needed.

**Cameras are found automatically.** Turn them on, on the same network as this computer. The Cameras tab shows
a live picture of every camera it finds; the others say "Camera not detected". While a take is open the
tab shows that take instead: press **Close** in the top bar to go back to the cameras.

### Live calling at the court

1. Mount and aim the cameras, and connect this computer to their router (cable if possible).
2. Start the web app (above) and check all pictures in **Cameras**.
3. **Live calling → 1. Calibrate cameras:** for each camera press **Take picture**, click the court lines and
   press **Fit**. Do not move the cameras afterwards; if one moves, take a new picture and calibrate it again.
4. **2. Call lines:** pick the near or far half, singles or doubles, and press **Start live calling**. The first
   start takes about 10 seconds.

### Recording a take

1. **Record → 1. Calibrate cameras**, as for live calling. A take uses its day's calibration, so do not move the
   cameras after it.
2. **2. Record:** choose singles or doubles and press **Record**, then **Stop recording**. You can close the page
   meanwhile. No line calls are made while recording.
3. The take opens from **Takes** when its video is ready: this takes about 2 to 3 times as long as the take.

Recording needs about 25 GB of disk space per hour. It stops by itself, and keeps the take, before the disk is full.

First-time install, sounds, limits and troubleshooting: [`app/README.md`](app/README.md).

## Process a recorded take (command line)

```bash
PY=~/.pyenv/versions/tennis-analysis-env/bin/python
$PY -m pip install -e ".[live]"   # once: the linecaller package and its live extras

$PY -m linecaller.tools.calibrate_court <date>/<time>   # click court points, once per session
$PY -m linecaller.tools.process_take <date>/<time>      # detect, find bounces, call IN/OUT, render a video
$PY -m linecaller.tools.review_calls <date>/<time>      # check and label the calls (http://localhost:8092)
$PY -m linecaller.tools.run_eval --session <date> --out eval/report.md   # score against your labels
```

Recordings are saved in `recordings/<date>/<time>/`. Details: [`docs/line-calling.md`](docs/line-calling.md).
Replay a recording through the live program: `$PY -m linecaller.live.main --simulate --session-date <date>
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
  matched).
- **Setup:** [`pi-setup.md`](docs/pi-setup.md) (Pi, deploy, discovery),
  [`pi-wifi-setup.md`](docs/pi-wifi-setup.md), [`camera-positions.md`](docs/camera-positions.md),
  [`camera-settings.md`](docs/camera-settings.md) (sensor, exposure, gain).
- **Plans not started:** [`ball-detection-retraining-v3.md`](docs/ball-detection-retraining-v3.md).
- **Findings:** [`preprocessing-findings.md`](docs/preprocessing-findings.md),
  [`camera-test-log.md`](docs/camera-test-log.md),
  [`speed-benchmark.md`](docs/speed-benchmark.md),
  [training best practices](models/ball_detection/TRAINING_BEST_PRACTICES.md).
- **History** (frozen): `docs/history/` and the executed plans in `docs/superpowers/`.

`scripts/check_docs.sh` checks that every doc path named in docs and code exists.
