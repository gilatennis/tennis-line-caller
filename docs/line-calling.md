# Line calling: run, review, label, score

How to turn a synchronized, calibrated recording into IN/OUT calls, check them by eye, and
measure accuracy. Status and current accuracy figures: `docs/roadmap.md`.

```
videos → ball detections → rallies + moving ball → 2D bounces per camera → court position
       → events per court half → IN/OUT (lines are IN) → calls.csv, court_map.png, demo.mp4
```

All commands below use `PY=~/.pyenv/versions/tennis-analysis-env/bin/python` and a take named
`<date>/<time>` under `recordings/`, e.g. `2026-09-15/11-05-57`.

## 1. Calibrate the court (once per session)

```bash
$PY processing/tools/calibrate_court.py <take>             # click court points, per camera
$PY processing/tools/calibrate_court.py <take> --fit-only  # refit from saved clicks
$PY processing/tools/calibrate_court.py <take> --check     # overlay court lines on another take
```

Writes `calibration/<date>/cam<N>.json` (homography plus lens terms; target under 5 px RMS).
The fit tries extra lens terms (k2 and distortion centre) and keeps them only if they at least
halve the RMS; in practice the 135° cameras (0 and 5) need them. Run `--check` on every take: if a
camera's lines don't sit on the court, it moved (see "Camera moved during a take").

## 2. Run the pipeline

```bash
$PY processing/tools/process_take.py <take>               # all stages
$PY processing/tools/process_take.py <take> --dry-run     # show what would run
$PY processing/tools/process_take.py <take> --from calls  # force calls (and later stages)
$PY processing/tools/process_take.py <take> --no-render   # skip the demo video
$PY processing/tools/process_take.py <take> --mode doubles
```

Stages: `detect` (about 2 min per take on the GPU box) → `clean` → `calls` → `render` (about 6 min).
A stage is skipped when its outputs are newer than its inputs and its code, so after a code change
only what changed reruns. It stops before detection if the session has no court calibration.

Outputs, in `recordings/<take>/analysis/` (gitignored):
- `detections.csv`, `moving.csv`, `rallies.csv`, `static_spots.csv`: detector and cleaning output.
- `calls.csv`: one row per event: half, time, cameras, per-camera and combined court position,
  spread, signed distance to the line, call, flags, and `rejected` with the reason.
- `court_map.png`: top-down map (X+ on the left, seen from behind the near baseline). Hollow
  markers are rejected events, squares are single-camera events.
- `demo.mp4`: six camera tiles plus a live map.

Single stages, when needed: `processing/tools/call_lines.py <take>` and
`processing/tools/render_demo.py <take> [--start S --end S]`.

**Singles or doubles.** Singles by default (sidelines ±4.115 m). For doubles, put
`{"mode": "doubles"}` in `recordings/<take>/match.json` (±5.485 m) or pass `--mode`, which
overrides the file. `calls.csv`, the review page and each label record the mode; the eval report
warns when labels and calls disagree.

**Rejected events.** `suspect_hit` (projects more than 3 m outside the court, or cameras disagree
by more than 3 m: usually racket hits) and `air_ball` (a single-camera event whose ball never comes
near the ground) are kept in `calls.csv` but not announced.

## 3. Frame rate, missing cameras, moved cameras

- **Frame rate.** Every stage reads the take's fps from its videos and scales its settings (tuned
  at 30 fps) with `processing/timebase.py`. A take whose videos have different frame rates is
  refused. Accuracy has only been measured at 30 fps. The system targets 60 fps: see the roadmap,
  "Frame rate".
- **Missing cameras.** A take may have any subset of the six cameras. A half with no camera is
  reported as not called. With one camera on a half, every event there is single-camera, which is
  the weakest kind (84% precision vs 99% for multi-camera on 2026-09-15).
- **Camera moved during a take.** Put `recordings/<take>/camera_moves.json` next to the videos,
  mapping camera id to the first frame after the move, e.g. `{"0": 1100}`. The calls stage then
  ignores that camera from that frame on, and the review page draws no court lines on it.
  `process_take.py` reruns the calls when this file changes.

## 4. Review and label

```bash
$PY processing/tools/review_calls.py <take> --extract-only   # build the image cache (~2 min)
$PY processing/tools/review_calls.py <take>                  # serve on http://localhost:8092
$PY processing/tools/review_calls.py <take> --host <tailscale-ip> --port 8092   # reach it remotely
$PY processing/tools/review_calls.py <take> --only single_camera              # one flag only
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
$PY eval/run_eval.py --session 2026-09-15 --out eval/report.md
$PY eval/run_eval.py --takes 11-18-43 --out /tmp/report.md
```

The report gives precision (announced events that are real bounces), IN/OUT accuracy (all, close,
clear), a confusion table, a breakdown by flag, and how many real bounces each rejection rule
dropped. A label matches a call in the same take and half within 2 frames at 30 fps (the same time
at other rates). UNSURE and unmatched labels are counted, not dropped. Labels only exist for detected
events, so missed bounces are invisible: the figures are precision and call accuracy, not recall.

Labels grade the pipeline; don't tune on a take you will quote. 10-58-29 and 11-05-57 were used
for tuning; 11-18-43 is the only untuned take.
