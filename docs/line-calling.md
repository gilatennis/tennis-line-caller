# Line calling: run, review, label, score

How to turn a synchronized, calibrated recording into IN/OUT calls, check them by eye, and
measure accuracy. Status and current accuracy figures: `docs/roadmap.md`.

```
videos → ball detections → rallies + moving ball → 2D bounces per camera → court position
       → events per court half → IN/OUT (lines are IN) → calls.csv, court_map.png, demo.mp4
```

All commands below use `PY=~/.pyenv/versions/tennis-analysis-env/bin/python` and a take named
`<date>/<time>` under `recordings/`, e.g. `2026-09-15/11-05-57`.

Takes recorded with the app's Record tab (or `linecaller/live/main.py`) since 2026-12-20 first hold only `raw/` (each
camera's H.264 as received). `main.py` aligns them automatically after stop; to do it by hand:
`$PY -m linecaller.tools.align_take recordings/<take>` (writes `camera_*.mp4`, their
`capture_ns.csv` sidecars and `recording_summary.json`).

## 1. Calibrate the court (once per session)

```bash
$PY -m linecaller.tools.calibrate_court <take>             # click court points, per camera
$PY -m linecaller.tools.calibrate_court <take> --fit-only  # refit from saved clicks
$PY -m linecaller.tools.calibrate_court <take> --check     # overlay court lines on another take
```

Writes `calibration/<date>/cam<N>.json` (homography plus lens terms; target under 5 px RMS).
The fit tries extra lens terms (k2 and distortion centre) and keeps them only if they at least
halve the RMS; in practice the 135° cameras (0 and 5) need them. Run `--check` on every take: if a
camera's lines don't sit on the court, it moved (see "Camera moved during a take").

## 2. Run the pipeline

```bash
$PY -m linecaller.tools.process_take <take>               # all stages
$PY -m linecaller.tools.process_take <take> --dry-run     # show what would run
$PY -m linecaller.tools.process_take <take> --from calls  # force calls (and later stages)
$PY -m linecaller.tools.process_take <take> --no-render   # skip the demo video
$PY -m linecaller.tools.process_take <take> --mode doubles
```

Stages: `detect` (about 2 min per take on the GPU box) → `clean` → `calls` → `render` (about 6 min).
A stage is skipped when its outputs are newer than its inputs and its code, so after a code change
only what changed reruns. It stops before detection if the session has no court calibration.

Outputs, in `recordings/<take>/analysis/` (gitignored):
- `detections.csv`, `moving.csv`, `rallies.csv`, `static_spots.csv`: detector and cleaning output.
- `calls.csv`: one row per event: half, time, cameras, per-camera and combined court position,
  spread, signed distance to the line, call, flags, and `rejected` with the reason.
  Columns, units and readers: `linecaller/core/schema.py` (`t` is in frames).
- `court_map.png`: top-down map (X+ on the left, seen from behind the near baseline). Hollow
  markers are rejected events, squares are single-camera events.
- `demo.mp4`: six camera tiles plus a live map.

Single stages, when needed: `linecaller/calls/call_lines.py <take>` and
`linecaller/tools/render_demo.py <take> [--start S --end S]`.

**Singles or doubles.** Singles by default (sidelines ±4.115 m). For doubles, put
`"mode": "doubles"` in `recordings/<take>/take.json` (±5.485 m) or pass `--mode`, which
overrides the file. `calls.csv`, the review page and each label record the mode; the eval report
warns when labels and calls disagree.

**Rejected events.** `suspect_hit` (projects more than 3 m outside the court, or cameras disagree
by more than 3 m: usually racket hits) and `air_ball` (a single-camera event whose ball never comes
near the ground) are kept in `calls.csv` but not announced.

## 3. Frame rate, missing cameras, moved cameras

- **Frame rate.** Every stage reads the take's fps from its videos and scales its settings (tuned
  at 30 fps) with `linecaller/core/timebase.py`. A take whose videos have different frame rates is
  refused. Accuracy has only been measured at 30 fps. The system targets 60 fps: see the roadmap,
  "Frame rate".
- **Missing cameras.** A take may have any subset of the six cameras. A half with no camera is
  reported as not called. With one camera on a half, every event there is single-camera, which is
  the weakest kind (84% precision vs 99% for multi-camera on 2026-09-15).
- **Camera moved during a take.** Put a `"camera_moves"` key in `recordings/<take>/take.json` next to the videos,
  mapping camera id to the first frame after the move, e.g. `{"camera_moves": {"0": 1100}}`. The calls stage then
  ignores that camera from that frame on, and the review page draws no court lines on it.
  `process_take.py` reruns the calls when this file changes.
  Takes recorded before `take.json` have `match.json` / `camera_moves.json`; `tools/migrate_take_json.py`
  merges them into `take.json` (`--dry-run` lists what it would change).

## 4. Review and label

```bash
$PY -m linecaller.tools.review_calls <take> --extract-only   # build the image cache (~2 min)
$PY -m linecaller.tools.review_calls <take>                  # serve on http://localhost:8092
$PY -m linecaller.tools.review_calls <take> --host <tailscale-ip> --port 8092   # reach it remotely
$PY -m linecaller.tools.review_calls <take> --only single_camera              # one flag only
```

Each event shows 11 frames around the bounce from every camera on that half, with court lines.
Keys: `I` IN, `O` OUT, `N` not a bounce, `U` unsure, `C` toggle close call; arrows step through
events, Space jumps to the next unlabelled one.

The page is blind by default: it hides the system's call until you label the event (`--show-call`
shows it from the start). Each label keeps `blind`, `first_label` and `revealed_label`, so the
report can count labels changed after seeing the call. Labels are saved on every key press to
`eval/bounces.json` (committed); labelling again replaces the label.

## 5. Score

```bash
$PY -m linecaller.tools.run_eval --session 2026-09-15 --out eval/report.md
$PY -m linecaller.tools.run_eval --takes 11-18-43 --out /tmp/report.md
```

The report gives precision (announced events that are real bounces), IN/OUT accuracy (all, close,
clear), a confusion table, a breakdown by flag, and how many real bounces each rejection rule
dropped. A label matches a call in the same take and half within 2 frames at 30 fps (the same time
at other rates). UNSURE and unmatched labels are counted, not dropped. Labels only exist for detected
events, so missed bounces are invisible: the figures are precision and call accuracy, not recall.

Labels grade the pipeline; don't tune on a take you will quote. 10-58-29 and 11-05-57 were used
for tuning; 11-18-43 is the only untuned take.

## 6. Replay mode: calls as the video plays

`replay_take.py` reads a take frame by frame, as if live, and prints each call a fixed
delay after its bounce. It never uses a frame later than the current one.

```bash
$PY -m linecaller.tools.replay_take 2026-09-15/11-05-57               # saved detections
$PY -m linecaller.tools.replay_take 2026-09-15/11-05-57 --source detect --seconds 70
$PY -m linecaller.tools.compare_calls 2026-09-15/11-05-57             # replay vs offline
$PY -m linecaller.tools.run_eval --takes 11-05-57 --calls analysis/replay/calls.csv
```

- **Sources:** `--source cache` (default) streams `analysis/detections.csv` and runs about
  5–15× real time. `--source detect` runs the ball detector on the six videos and runs
  about 0.33× real time on the GPU box, which is what the speed benchmark is for.
- **Output:** one line per call, e.g. `0:54.2  near  IN   -2.66 m  cams 0 1 2  (+1.00 s)`,
  where the last figure is the delay from bounce to call. It writes
  `analysis/replay/calls.csv` (offline columns plus `emit_frame`, `delay_s`) and
  `analysis/replay/summary.json`.
- **How it works:** the offline stages run causally. The parked-ball filter, fast-ball
  test and rally tracker (`stream_motion.py`, `stream_rallies.py`) give exactly the
  offline result, just later. Tracks come from the same `TrackLinker` the offline path
  uses. A bounce is final once its track has the 6 points after it that the fit uses.
  When a rally closes, offline linking re-runs on exactly that rally
  (`linecaller/calls/replay.py`).
- **Differences from offline:**
  - events are numbered in announcement order;
  - `rally_start` marks the first event announced in a rally;
  - a rally's first event waits until the rally is confirmed (≥ 1.5 s of play).
- **Delay:** about 1.1 s median for a mid-rally bounce. Most of that is the ±0.5 s window
  the parked-ball filter needs.


## 7. Fake live test

Live calling end to end on this machine, without the Pis: fake Pis stream a recorded take on
loopback like the real cameras, the app calls it live, and a check compares the run with the
take's trusted calls. One run per take and half.

1. Convert the take once (writes `<take>/fake60/`):
   ```bash
   $PY -m linecaller.tools.make_fake60 <date>/<time>
   ```
2. Quit `main.py` (only one program may hold the stream ports), then start the app with the
   fake camera config (`cameras.fake.json` is written by `fake_pis` in step 3; the app reads
   it only when a run starts):
   ```bash
   cd app/server && LINEAPP_RIG_FILE=cameras.fake.json $PY -m lineapp
   ```
3. Start the fakes, before pressing Start in the app:
   ```bash
   $PY -m linecaller.tools.fake_pis <date>/<time> --half near
   ```
4. Start the run with the take's own calibration day and mode (the page would use the newest calibration):
   ```bash
   curl -X POST localhost:8100/api/live -H 'Content-Type: application/json' \
     -d '{"half": "near", "mode": "singles", "calib_day": "<date>"}'
   ```
   Watch the calls arrive in Live calling. The Cameras page plays the fakes too; they start again from the
   beginning for the run, but exit if a page has played them to the end (then repeat step 3).
5. When the fakes reach the end of the file (`fake_pis` exits), press Stop. The run is saved
   in `app/server/live-runs/<run_id>/`.
6. Check the run:
   ```bash
   $PY -m linecaller.tools.check_fake_live <date>/<time> <run_id>
   ```
   It prints (a) engine: the run's own saved detections replayed give exactly its calls;
   (b) reference: the trusted `analysis/detections.csv`, with the same frames and cameras
   blanked as live skipped, gives the same calls within `compare_calls`' pass marks (≥ 98%
   matched, ≤ 2% extra, ≥ 98% same call and rejection) and every frame maps to the take at the
   same offset; (c) cost: calls lost to the skips, share of frames searched, missing camera
   images, bounce-to-call delay, and live and trusted calls scored against `eval/bounces.json`.
   Exit code 0 only if (a) and (b) pass. If (b) fails, build the reference from detection on
   the converted 60 fps files: if that passes, the loss is the re-encode, not the pipeline.
   `--reference converted` builds it with the live detector and GStreamer decoding (cached in
   `fake60/detections_gst_<setting>_phase<p>_cams<ids>.csv`, keyed by the detector setting).

Results of the 2026-12-22 runs on all 4 halves of 09-15: `roadmap.md` ("Fake live test").
Those runs were scripted: started with `POST /api/live` and stopped with `POST /api/runs/current/stop`.

To relabel calls a run makes that the trusted pipeline never showed you:
`$PY -m linecaller.tools.review_calls <date>/<time> --calls <calls.csv>` (labels still go to the
take in `eval/bounces.json`; images are cached next to the calls file).

## 8. Live calling with the real cameras

Streaming works with the real Pis (2026-12-23, in a room); calls are **not yet tested on a real court**. Calls one court half live from the
operator app.

Steps: `README.md`, "Live calling at the court". The app calibrates on a picture from the live cameras, so no take
has to be recorded first; the cameras must not move afterwards. Start the app without `LINEAPP_RIG_FILE`. Each run is
saved in `app/server/live-runs/<run_id>/`.

At least 2 of the half's 3 cameras must be calibrated. Limits and what the page shows:
`app/README.md`, "Live calling".
