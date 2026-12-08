# Review page + evaluation harness (Phase 0 prototype on 09-15) — design

> Historical (executed, frozen 2026-12-08). Current: `docs/line-calling.md`, `docs/roadmap.md`.

Date: 2026-12-07 · Status: builder's design (the user asked for autonomous work on the next phase)

## Intent

The 09-15 demo produces calls, but its accuracy is unknown. Roadmap Phase 0 needs ground truth and
a harness that scores the pipeline against it. The new 60 fps eval session can't be recorded yet,
because Phase 2's live checks need the hardware. So, per the roadmap, prototype the harness on
2026-09-15:

1. A **review page** where the user labels each system event quickly: in, out, not a bounce, or
   unsure, plus whether the call is close.
2. A **label store**, `eval/bounces.json`, which is committed and survives pipeline re-runs.
3. **`eval/run_eval.py`**, which scores any `calls.csv` against the labels: call accuracy (all
   events and close calls), detection precision, and the same split by flag.

Only the user can do the labelling. The deliverable is the tooling, plus an empty-label run that
proves the harness works end to end.

## Goals

- **Labelling is fast:** one keypress per event, with the frames already extracted.
- **Labels are honest:** the page is **blind by default**. It hides the system's call, position
  and flags until the event is labelled, so the human isn't anchored. `--show-call` turns blind
  mode off.
- **Labels survive pipeline changes:** a label is keyed by session, take, court half and bounce
  frame, not by event number. The harness matches labels to calls by time.
- **Close calls get their own figure:** a `close` flag per label, so accuracy is reported for all
  events and for close calls (roadmap insight #5).
- **Held-out takes come first:** the page and docs say to label 11-05-57 and 11-18-43 before
  10-58-29.

## Non-goals

- **Bounce recall.** Labels come from system events, so missed bounces are invisible. The report
  says so plainly. Adding missed bounces is a later step.
- **3D error.**
- **The 2D ball-centre reprojection check.**
- **New recordings.**

## Anti-goals

- Reporting an accuracy number without its denominator and the excluded classes (unsure,
  unmatched labels).
- A page that leaks the system's call while blind.
- Tuning pipeline thresholds against these labels. Thresholds stay frozen; labels grade, never tune.

## Design

### Label store: `processing/eval_labels.py`, file `eval/bounces.json`

- **File format:** `{"version": 1, "labels": [ {...}, ... ]}`.
- **Each label:** `session` (e.g. "2026-09-15"), `take` ("10-58-29"), `half` ("near" or "far"),
  `frame` (float, the system's bounce time in frames when labelled), `label` (IN, OUT,
  NOT_BOUNCE or UNSURE), `close` (bool), `note` (str), `labelled_at` (ISO time), and `event_hint`
  (the int event number when labelled; informational only).
- **API:**
  - `load_labels(path) -> list[dict]`
  - `save_labels(path, labels)`: atomic write (temp file plus replace), sorted by session, take,
    frame.
  - `upsert(labels, new, tol=2.0) -> list`: replaces the label with the same session, take and
    half and |frame difference| ≤ tol, otherwise appends.
  - `validate(label)`: raises ValueError on a bad field.
- `close` means the ball lands within about one ball width (about 7 cm) of a singles line, judged
  by eye.

### Scoring: `eval/run_eval.py`

`run_eval.py [--labels eval/bounces.json] [--session 2026-09-15] [--takes T ...] [--out PATH]`

- **Input:** each take's `recordings/<session>/<take>/analysis/calls.csv`.
- **Matching:**
  - same session, take and half;
  - |t − label.frame| ≤ 2 frames;
  - greedy, nearest pair first, one-to-one;
  - unmatched labels and unlabelled calls are counted, never dropped silently.
- **Metrics,** per take and in total, as `match_and_score(calls_df, labels, tol=2.0) -> dict`:
  - `n_calls`, `n_labelled`, `n_unmatched_labels`, and `n_unsure`, which is excluded from
    accuracy and reported;
  - detection precision: (IN + OUT labels) / (IN + OUT + NOT_BOUNCE labels);
  - call accuracy: over labels that are IN or OUT, the share where the system call equals the
    label. Reported for all, close-only and clear-only, each with its n;
  - a confusion matrix of system call (IN or OUT) against label (IN, OUT or NOT_BOUNCE);
  - accuracy and precision split by `suspect_hit` vs not, and single- vs multi-camera;
  - roadmap target line: the 70% target is the comparison.
- **Output:** a Markdown report to stdout, also written to `--out` when given. Every rate shows
  "k/n"; a rate with n = 0 prints "n/a".
- `eval/` is a top-level folder holding the committed labels and the script. The script imports
  from `processing/` through a `sys.path` insert, the same way the tools do.

### Review page: `processing/tools/review_calls.py <date>/<time> [--port 8092] [--show-call]`

- **Extraction:** one sequential pass per video into `analysis/review_cache/`, reusing the
  `label_bounces.py` approach. For each event:
  - **Cameras:** every camera **of the event's half**, not just those that contributed, so the
    human also sees cameras the system ignored.
  - **Strip:** frames round(t)−5 … round(t)+5, a 220 px crop centred on the bounce's image point.
    That point is `court_to_image(cal, x_camN, z_camN)` for contributing cameras, and the
    combined x, z projected for the others. If it is NaN or off-image, the crop is centred.
  - **Context frame:** the frame at round(t), 480 px wide, with the projected court lines
    (`draw_court_overlay`) and a circle at the point.
  - **Blind mode:** no call text is drawn into the images.
- **Page:** one event at a time, with all strips and context frames.
  - Keys: I in, O out, N not a bounce, U unsure, C toggles close (it applies to the current
    label and can be pressed before or after), ←/→ move, Space jumps to the next unlabelled
    event.
  - A note field and a progress bar.
- **Blind (default):** the call, x/z, signed distance, spread and flags are hidden. After the
  event is labelled they are shown with a "system said" line, coloured by whether it agrees.
  `--show-call` shows them from the start.
- **Saving:** each change POSTs to the server, which upserts into `eval/bounces.json` under a
  lock. The page loads existing labels for the take and matches them to events by time
  (±2 frames, same half).
- **Server style:** the same as the existing tools (ThreadingHTTPServer, catch-all error
  handling).

## Done when

- Tests pass for the label store, the matching and scoring (synthetic), and the extraction and
  label POST of the review page.
- Real review caches are built for all three takes, and the page passes a browser smoke test,
  including a check that blind mode hides the call.
- `run_eval.py` runs on 09-15 with an empty or tiny label set and prints an honest "n/a" report.
- The results doc and roadmap are updated with how to label and what the harness reports.
