# 2026-09-15 line-calling demo — results

> Historical (frozen 2026-12-08). Current: `docs/line-calling.md` (how to run, label, score) and `docs/roadmap.md` (status, accuracy).

Date: 2026-12-07 · Branch `feat/0915-demo` · Spec: `docs/superpowers/specs/2026-12-06-0915-pipeline-demo-design.md`

The whole chain runs end to end on footage we already had, with no hand labels in the loop:

> video → ball detections (`moving.csv`) → 2D Kalman bounces per camera → court position through
> per-camera calibration → combined per court half → IN/OUT (singles court, lines are IN)

**Accuracy is unmeasured.** No labels exist yet. The numbers below are counts and self-consistency
signals (cross-camera spread), not correctness.

## Per take

10-58-29 is the tuning take. 11-05-57 and 11-18-43 were run **held out**, with every threshold frozen.

| Take | Events | IN | OUT | Suspect hits | Single-camera | Median spread near | Median spread far |
|---|---|---|---|---|---|---|---|
| 10-58-29 (tuning) | 272 | 186 | 18 | 68 | 37% | 0.54 m | 0.50 m |
| 11-05-57 (held out) | 340 | 226 | 32 | 82 | 36% | 0.59 m | 0.60 m |
| 11-18-43 (held out) | 196 | 124 | 22 | 50 | 30% | 0.52 m | 0.74 m |

- IN and OUT exclude suspect hits, which are counted separately. A suspect hit is a candidate that
  projects more than 3 m outside the singles court or whose cameras disagree by more than 3 m.
  Most of these are racket hits or balls in the air.
- The spread medians use multi-camera events only, grouped by camera half.
- The held-out takes look like the tuning take: spread is 0.5–0.75 m and about a third of events
  are single-camera. The far half of 11-18-43 is the worst case at 0.74 m, consistent with the cam4
  drift noted below.

## Calibration (fitted on 10-58-29, reused for all takes)

| Cam | Lens model | RMS (px) | Weight |
|---|---|---|---|
| 0 (135°, baseline near) | k1 + k2 + centre | 0.92 | 1.0 |
| 1 | k1 | 2.33 | 1.0 |
| 2 | k1 | 1.04 | 1.0 |
| 3 (90°) | k1 | 0.62 | 1.0 |
| 4 (135°) | k1 | 0.87 | 1.0 |
| 5 (135°, baseline far) | k1 + k2 + centre | 0.77 | 1.0 |

- Every camera is under the 5 px target, so none was flagged or down-weighted.
- With k1 alone, cams 0 and 5 reached 2.9 and 3.8 px, and their overlay lines visibly missed the
  white lines (the user noticed this). The fit now always tries the extra terms (k2 and the
  distortion centre). It keeps them only if they at least halve the RMS and the centre stays within
  10% of the image width of the image centre. For cams 1–4 the extra terms do not halve the RMS
  (cam1 2.33 → 1.61 px; cams 2–4 gain at most 0.2 px, and for cams 2 and 4 the centre also runs off
  the image), so they stay k1-only. RMS is measured on the clicks the fit used; there are no
  held-out points.
- Checked with `--check` overlays on 11-05-57 and 11-18-43: the lines sit on the court for every
  camera, so the cameras did not move. Frame 0 of cam2 in 11-18-43 is black in the video itself;
  the overlay on frame 100 fits.

## Frozen thresholds (set on 10-58-29 only)

- **2D bounce detection** (`processing/bounce_2d.py`):
  - MEAS_SIGMA=2, ACC_SIGMA_U=3, ACC_SIGMA_V=6, GATE_CHI2=16, MAX_GAP=3, MIN_TRACK=5;
  - VY_MIN=1.5, NIS_BREAK=9, FIT_POINTS=6, INIT_VEL_SIGMA=40, JOIN_RADIUS=60;
  - bounce hypothesis ρ ∈ {0.4, 0.6, 0.8}.
- **Combining and calling** (`processing/line_judge.py`):
  - grouping window: 4 frames, within one half only;
  - combined position: weighted median;
  - near_net: |z| < 2 m;
  - suspect_hit: more than 3 m out, or spread > 3 m.
- **Calibration:** target 5 px; stage 2 kept when it at least halves the RMS, with a centre shift
  of at most 0.1 × image width.

## Known issues and limits

- **Near/far alignment is unverified.** No bounce is seen by both halves, so each half is its own
  time base. Halves are never combined, and the demo shows them on one frame timeline only for
  display.
- **Cam4 drifts 1–2 frames late** during 11-05-57 and 11-18-43. This is not corrected; it probably
  widens the far-half spread in 11-18-43.
- **Frame rate:** every frame-based setting was tuned on these 30 fps takes. `processing/timebase.py`
  converts them to a take's real frame rate (read from its videos): frame counts and windows
  scale with fps, px/frame speeds inversely, px/frame² accelerations with its square. At 30 fps
  the conversion is exact: rerunning 10-58-29, 11-05-57 and 11-18-43 gave byte-identical
  `moving`, `rallies`, `static_spots` and `calls` CSVs and an identical eval report (2026-12-08).
  Accuracy at 60 or 90 fps has **not** been measured: that needs a labelled take at that rate.
  The two 60 fps clips here (07-06-25, 07-57-27) have no ball in play (4 and 9 detections), so
  they give 0 rallies with or without the conversion. The ball tracker's process noise keeps
  gravity right per step but is not fully rate-invariant, so 60 fps tracking is close to, not
  identical with, 30 fps tracking in seconds.
- **2D timing limit:** at 30 fps one frame is about 0.5 m of travel for a fast ball. `coarse_timing`
  marks bounces that could not be refined to sub-frame time.
- **Single-camera events (30–37%)** have no cross-check. On the tuning take 64 of 101 are far-half,
  48 of them cam4-only. On the held-out takes they split about evenly between the halves; cam5
  rarely registers a bounce at all.
- **Racket hits** still reach the output. Those that project far out are flagged `suspect_hit` and
  shown hollow; any that land inside the court look like bounces.
- **Agreement measure:** `agree_min_spread` now requires a detection from every contributing camera
  in the same frame, picks one detection per camera to minimise the largest pairwise distance, and
  takes the minimum over the ±5 frame window, so a third camera that disagrees can no longer be
  hidden by two that agree. An event's `t` is the median over contributing cameras.
  Median `agree_min_spread` over multi-camera events is **1.16 m (10-58-29), 1.66 m (11-05-57)
  and 1.43 m (11-18-43)**. That is 2–3× the bounce spread, and only 10–12% of events agree more
  closely than their spread. The likely reason: agreement uses raw detections at whole frames, and
  at 30 fps the ball moves about 0.5 m per frame. Spread instead uses each camera's sub-frame
  bounce estimate. Either way, the cameras disagree by about a metre, which is a 2D demo's real
  error bar. 1–2 multi-camera events per take have no frame with every camera and get `n/a`.

## Outputs (gitignored, per take in `recordings/2026-09-15/<take>/analysis/`)

- `calls.csv`: one row per event, with per-camera x/z, combined x/z, spread, agreement, signed
  distance, call and flags.
- `court_map.png`: top-down map, X+ on the left (as seen from behind the near baseline). Hollow
  markers are suspect, squares are single-camera events (no cross-check), grey spokes go to the
  per-camera positions; a legend is drawn on the map.
- `demo.mp4`: 1740×540 video, six camera tiles plus a live map. Markers appear only on cameras that
  saw the bounce. Single-camera events are squares on the map panel.
- `overlay_cam<N>.png`: calibration check per take.

Calibration: `calibration/2026-09-15/cam<N>.json` (committed).

## Reproduce

One command runs the whole pipeline on a take (videos → `detections.csv` → `moving.csv` +
`rallies.csv` → `calls.csv` + `court_map.png` → `demo.mp4`). It skips stages whose outputs are newer
than their inputs and code, so after a code change it redoes only what changed:

```bash
PY=~/.pyenv/versions/tennis-analysis-env/bin/python
$PY processing/tools/process_take.py 2026-09-15/<take>              # --dry-run to see the plan
$PY processing/tools/process_take.py 2026-09-15/<take> --from calls # force calls + render
$PY processing/tools/process_take.py 2026-09-15/<take> --no-render  # skip the demo video
```

It stops before running anything if the session has no court calibration. The stages one at a time:

```bash
$PY processing/tools/calibrate_court.py 2026-09-15/10-58-29 --fit-only   # refit from saved clicks
$PY processing/tools/calibrate_court.py 2026-09-15/<take> --check
$PY processing/tools/call_lines.py 2026-09-15/<take>
$PY processing/tools/render_demo.py 2026-09-15/<take>                    # ~6 min per take
```

### Singles or doubles

In/out is judged against the singles court by default (sidelines at ±4.115 m). For a doubles
take, put `{"mode": "doubles"}` in `recordings/<session>/<take>/match.json` (sidelines at
±5.485 m; the baselines are the same), or pass `--mode singles|doubles` to `call_lines.py`, which
overrides the file. Re-run `call_lines.py` after changing the mode.

- `calls.csv` has a `mode` column. The "suspect hit" check (more than 3 m outside) uses the same court.
- The review page shows SINGLES or DOUBLES in its header, and every label records the `mode` it
  was made under.
- The eval report prints the mode per take, and warns when labels were made under a different
  mode than the calls they are scored against.
- All 2026-09-15 takes are singles (`match.json` written for each).

## How to label and score

Label the calls by hand, then score the system against your labels.

1. Build the image cache for a take (one-off, about 2 min per take):
   `$PY processing/tools/review_calls.py 2026-09-15/<take> --extract-only`
2. Start the review page and open http://localhost:8092:
   `$PY processing/tools/review_calls.py 2026-09-15/<take>`
3. For each bounce, look at the strips (11 frames around the bounce from every camera on that half)
   and press a key:
   - `I` = IN, `O` = OUT, `N` = not a bounce, `U` = unsure;
   - `C` toggles "close call" (once the event has a label);
   - the arrow keys step through events, and Space jumps to the next unlabelled one.

   The page is blind by default. It hides the system's call until you have labelled the event.
   `U` (unsure) does not reveal the call. Pass `--show-call` to see it from the start.
   Each label records `blind` (whether the page was blind at the first write) and `first_label`
   (the first label written) and `revealed_label` (the label at the first write that revealed the call;
   absent while the event is only UNSURE). All three are kept when you relabel.
4. Labels are saved after every key press to `eval/bounces.json`, which is committed.
   Labelling an event again replaces its label.
5. Score: `$PY eval/run_eval.py --session 2026-09-15 --out eval/report.md`.
   - The report gives precision, IN/OUT accuracy (all, close, clear), a confusion table, and a
     breakdown by flag (suspect_hit, single_camera, multi_camera).
   - Each rate is shown as k/n. A rate with nothing to count prints `n/a`.
   - A label matches a call when both are in the same take and half and within 2 frames.
   - UNSURE labels and labels that match no call are counted, never dropped.
   - Labels come only from detected events, so missed bounces are invisible: the figures are
     detection precision and call accuracy, not recall.
   - Per take and in the Total it counts labels revised after the call was revealed, labels made
     with the call visible, and labels with unknown provenance (older labels without the fields).
   - Labels of a take with no usable calls.csv are listed as "labels not scored".

Start with the held-out takes 11-05-57 and 11-18-43 (spec §6). The thresholds were set on 10-58-29,
so its score is optimistic.
