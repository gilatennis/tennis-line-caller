# Review page + evaluation harness Implementation Plan

> Historical (executed, frozen 2026-12-08). Current: `docs/line-calling.md`, `docs/roadmap.md`.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Blind review page for labelling system bounce calls, a durable label store, and a scorer that reports call accuracy against those labels on 2026-09-15.

**Architecture:**
- **Label store:** a shared module for `eval/bounces.json`.
- **Scorer:** a script matching `calls.csv` rows to labels by time within each half.
- **Review page:** a local web page in the style of `label_bounces.py` and `calibrate_court.py`. It extracts strips and context frames per event and posts labels to the store.

**Tech Stack:** Python 3 (`~/.pyenv/versions/tennis-analysis-env/bin/python`), numpy, pandas, OpenCV, stdlib http.server, unittest.

**Spec:** `docs/superpowers/specs/2026-12-07-review-eval-harness-design.md`

## Global Constraints

- Tests use unittest, run from `processing/`: `~/.pyenv/versions/tennis-analysis-env/bin/python -W error -m unittest test_<name> -v`. The full suite must stay green (102 OK at the start).
- Do not change any threshold in `processing/bounce_2d.py` or `processing/line_judge.py`. Labels grade the pipeline; they never tune it.
- Label values are exactly `IN`, `OUT`, `NOT_BOUNCE` and `UNSURE`. Halves are exactly `near` and `far`.
- The match tolerance is 2.0 frames, within the same session, take and half; matching is greedy, nearest first, one-to-one.
- Every reported rate shows `k/n`, and n = 0 prints `n/a`. UNSURE labels and unmatched labels are counted and printed, never silently dropped.
- The review page is blind by default: the call, x/z, signed distance, spread and flags are not sent to the page, and not drawn in images, until the event has a label. `--show-call` disables blind mode.
- Existing interfaces to reuse:
  - `calibration.load_calibration(path)` and `calibration.court_to_image(cal, xz: (N,2) array) -> (N,2)`, which returns NaN where the model is invalid;
  - `tools/calibrate_court.draw_court_overlay(img, cal, show_clicks=False)`;
  - the calls.csv columns `event, rally, t, half, cams (space-separated ints), x, z, spread, agree_min_spread, agree_offset, signed_distance, call, flags (space-separated), x_cam0..z_cam5`.
- Commit lines end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **Blind-mode leak:** the system call must not reach the page before a label exists. That covers the JSON events endpoint and image text. Test the events payload.
2. **Labels for events that no longer exist** after a pipeline re-run should appear as `n_unmatched_labels`. They must not vanish or crash the scorer. Test this.
3. **Two labels within 2 frames in the same half** must be replaced by upsert, not duplicated, and labels in different halves at the same frame stay separate. Test both.
4. **A take whose calls.csv is missing:** the scorer reports it and continues. Test this.
5. **Concurrent saves** from fast keypresses: the server serialises writes with a lock, and the file is written atomically. Test atomicity by checking that no temp file is left behind and the result is valid JSON.

---

### Task 1: Label store

**Files:** Create `processing/eval_labels.py`, `processing/test_eval_labels.py`.

**Interfaces:**
- Produces:
  - `LABELS = ("IN", "OUT", "NOT_BOUNCE", "UNSURE")` and `DEFAULT_PATH` (repo-root `eval/bounces.json`);
  - `load_labels(path) -> list[dict]`, which returns `[]` if the file is missing;
  - `save_labels(path, labels)`: atomic, sorted by (session, take, frame), creates the parent folder, writes `{"version": 1, "labels": [...]}`;
  - `validate(label)`, which raises ValueError;
  - `upsert(labels, new, tol=2.0) -> list`, which validates and returns a new list;
  - `find(labels, session, take, half, frame, tol=2.0) -> dict | None`.
- A label dict holds: session, take, half, frame (float), label, close (bool), note (str), labelled_at (str), event_hint (int or None).

- [ ] Step 1: Write the tests:
  - round trip;
  - a missing file gives `[]`;
  - validate rejects a bad label value, a bad half, a non-numeric frame, and a non-bool close;
  - upsert replaces at |Δframe| = 1.9 in the same half and appends at 2.1;
  - the same frame in a different half or take appends;
  - save leaves no `*.tmp` file and the JSON parses;
  - find returns the nearest label within tol.
- [ ] Step 2: Run them and see them fail. Implement. Run them and see them pass, then run the full suite.
- [ ] Step 3: Commit: `feat(eval): label store for reviewed bounces`.

### Task 2: Scorer

**Files:** Create `eval/run_eval.py`, `processing/test_run_eval.py`. The test imports run_eval by adding `../eval` to sys.path.

**Interfaces:**
- Consumes Task 1.
- Produces:
  - `match(calls_df, labels, tol=2.0) -> list[tuple[int | None, dict | None]]` gives (calls row index, label) pairs, including unmatched entries on both sides;
  - `score(calls_df, labels, tol=2.0) -> dict` returns the keys `n_calls, n_labelled, n_matched, n_unmatched_labels, n_unsure, precision (k, n), acc_all (k, n), acc_close (k, n), acc_clear (k, n), confusion {sys_call: {label: count}}, by_flag {"suspect_hit"/"not_suspect"/"single_camera"/"multi_camera": {"precision": (k, n), "acc": (k, n)}}`;
  - `report(session, per_take: dict[str, dict | None]) -> str` gives the Markdown; a None value means calls.csv is missing;
  - `main(argv=None)`.
- Single-camera means `"single_camera" in flags`. Accuracy counts matched labels in {IN, OUT} where `call == label`. Precision is matched IN+OUT over matched IN+OUT+NOT_BOUNCE. UNSURE is excluded from both and counted.

- [ ] Step 1: Write the tests, using small synthetic DataFrames:
  - perfect labels give 100% with the exact k/n;
  - one OUT labelled IN gives acc_all (1, 2), and the confusion matrix is correct;
  - NOT_BOUNCE lowers precision and is excluded from accuracy;
  - UNSURE is counted and excluded;
  - close and clear are split correctly;
  - a label at a frame with no call within 2 lands in n_unmatched_labels;
  - a label in the other half at the same t does not match;
  - two calls 1 frame apart with one label match only the nearer one;
  - the report prints "n/a" for n = 0 and the "k/n" form otherwise, and lists a missing take;
  - `main` with `--takes` pointing at a temp recordings root writes `--out`. Add a hidden `--root` arg, default the repo root.
- [ ] Step 2: Make the tests fail, implement, make them pass, then run the full suite.
- [ ] Step 3: Commit: `feat(eval): score calls.csv against reviewed labels`.

### Task 3: Review page

**Files:** Create `processing/tools/review_calls.py`, `processing/test_review_calls.py`.

**Interfaces:**
- Consumes Task 1, calibration, and draw_court_overlay.
- Produces:
  - `HALF = 5`, `CROP = 110`, `CTX_W = 480`;
  - `half_cams(half) -> tuple` gives (0, 1, 2) for near and (3, 4, 5) for far, via `court.half_of_camera`;
  - `bounce_point(row, cam, cal) -> (u, v) | None`: uses the camera's own x_camN/z_camN if present, otherwise the combined x/z; None if NaN or outside the image;
  - `extract(take_dir, calls_df, cals, cache_dir)`: one sequential pass per camera. It writes `strip_<event>_<cam>.jpg` (11 tiles of 220×220, black where a frame is missing) and `ctx_<event>_<cam>.jpg` (480 px wide, court overlay plus a circle). It skips existing files, and no call text goes into the images;
  - `events_payload(calls_df, take_labels, blind=True) -> list[dict]`: always carries event, rally, t, half, the cameras shown, and contributing cams. It includes call, x, z, signed_distance, spread, agree_min_spread and flags only when `not blind` or the event has a matched label;
  - `make_server(take_dir, calib_dir, labels_path, port, blind) -> ThreadingHTTPServer`, with these routes:
    - `GET /`;
    - `GET /events` gives the payload;
    - `GET /img/<name>`, restricted to the cache folder (no path traversal);
    - `POST /label` takes `{event, label?, close?, note?}`, upserts into labels_path under a lock and returns the updated event payload, which reveals the call once labelled;
    - errors come back as JSON `{error}` with code 400 or 500.
- Session and take come from the take_dir path (`.../<session>/<take>`).
- The page itself (PAGE HTML/JS) follows the spec's key bindings. After a label it shows "system said: IN/OUT" in green when it agrees and red when it doesn't.

- [ ] Step 1: Write the tests:
  - `bounce_point` handles own-cam, fallback, NaN and off-image cases with a synthetic calibration (reuse `test_helpers_calibration.synthetic_cal()` or the T5-style builder in `test_line_judge.py`);
  - `extract` on a tiny synthetic take: write 3 short videos with cv2.VideoWriter (mp4v) and a calls_df with 2 events. Check the expected files and the strip size (220 × 11·220), that a second run writes nothing new, and that only cameras of the event's half get files;
  - `events_payload` in blind mode omits `call`, x, z, signed_distance, spread and flags for unlabelled events and includes them for labelled ones; `blind=False` includes them for all;
  - the server: start on port 0 in a thread, then
    - POST a label and check that `eval` labels_path has it with the right session, take, half and frame and that the response carries `call`;
    - a bad label gives 400 `{error}`;
    - `/img/../../x` gives 4xx;
    - 20 rapid POSTs in threads leave valid JSON with no duplicates.
- [ ] Step 2: Make the tests fail, implement, make them pass, then run the full suite.
- [ ] Step 3: Commit: `feat(tools): blind review page for bounce calls`.

### Task 4: Real-data run and docs (controller)

- [ ] Build the caches: run `review_calls.py 2026-09-15/<take> --extract-only` for all three takes. Add the `--extract-only` flag in Task 3.
- [ ] Browser smoke test on 11-05-57:
  - the page loads and the strips show the ball;
  - blind mode hides the call;
  - pressing I reveals it and writes `eval/bounces.json`.
  Then remove the smoke-test label so the store stays empty or real.
- [ ] Run `eval/run_eval.py --session 2026-09-15` and check it prints n/a with zero labels.
- [ ] Docs:
  - in `docs/0915-demo-results.md`, replace "Next" with a "How to label and score" section;
  - in `docs/roadmap.md`, update the Evaluation harness row to 🟡.
  Commit with `docs: review page and eval harness usage`.
