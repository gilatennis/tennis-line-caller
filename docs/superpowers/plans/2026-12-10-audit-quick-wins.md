# Audit Quick Wins Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix the ball-tracker coasting bug and land audit quick wins 1–6 (dead code, superseded tools, fps defaults, schema docs, FastAPI exception handlers, imports and formatting). Calls must not change.

**Architecture:** Small, independent commits on one branch, `refactor/audit-quick-wins`. Only Task 1 changes behaviour. Every other task is a deletion, a doc fix or a refactor that keeps behaviour. The formatting commit goes last, so `git blame` stays readable for everything before it.

**Tech Stack:** Python 3.11, pytest, ruff 0.15, FastAPI.

**Spec:** `docs/superpowers/specs/2026-12-10-codebase-audit.md`. This is the combined audit (Task 0 commits it). The detailed per-area reports were scratch files; this plan quotes everything it needs from them.

## Global Constraints

- Python: `P=~/.pyenv/versions/tennis-analysis-env/bin/python`.
- Core suite: `$P -m pytest -q -p no:cacheprovider` from the repo root. Baseline: **332 passed**.
- Server suite: `cd app/server && $P -m pytest -q -p no:cacheprovider`. Baseline: **68 passed**.
- Never run `process_take.py`, `call_lines.py` or `offline_detect` on the labelled takes 10-58-29, 11-05-57 and 11-18-43. Never use take 2026-09-15/09-20-36.
- Do not push. Merging to master is the user's call.
- `scripts/check_docs.sh` must exit 0 after any doc edit.
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Why no eval re-run

`offline_detect` writes the raw `det` rows and the tracker's rows to `detections.csv`. Every downstream stage reads only `kind == "det"` (`clean_rallies.py:119`, `replay_session.py:20`, `testing.py:61`). So the tracker fix (Task 1) changes only the tracked rows, the per-camera track stats, and the live app's debug overlay. Calls and `eval/report.md` cannot move. No other task changes behaviour.

## Review Focus

1. A track that has just passed `max_coast` must not be returned, in any of the three return paths (`predict`, `update` with no detections, `update` with detections). Task 1 tests all three.
2. Deleting the live-app code must not break `python -m linecaller.live.main --help` or importing any `linecaller.live` module. Task 2 checks by importing every module.
3. `clean_rallies` run directly with no fps argument must use the take's real frame rate, not 30. Task 4 tests this.
4. With the exception handlers, the routes must return the same status codes and `detail` text as before: 404 `"<take>: take not found"`, 409 with the RunBusy message. Task 5's tests and the existing server tests cover this.
5. The import-sort and format commits must not change the AST. ruff format guarantees this; the suites confirm it.

---

### Task 0: Branch and commit the audit as the spec

- [ ] **Step 1:** `git checkout -b refactor/audit-quick-wins` from master.
- [ ] **Step 2:** Copy `/tmp/claude-1000/s/672213918280/scratchpad/audit/README.md` to `docs/superpowers/specs/2026-12-10-codebase-audit.md`. Put a first line under the title saying the detailed reports were not kept.
- [ ] **Step 3:** Commit this plan and the spec: `docs: codebase audit and quick-wins plan`.

### Task 1: Tracker returns a track in the same tick it is removed

**Files:**
- Modify: `linecaller/detect/ball_tracker.py:84-91,117-118,177-185,240-243`
- Create: `tests/test_ball_tracker.py`

**Interfaces:** Produces `BallTracker._remove_dead(cam_id: int) -> list[Track]`, which returns the surviving list (the same object it stores in `self._tracks[cam_id]`).

- [ ] **Step 1: Write the failing tests** in `tests/test_ball_tracker.py` (2-space indent, matching `ball_tracker.py`; Task 7 reformats everything):
  - Helper `confirmed(tracker, cam=0)`: call `tracker.update(cam, [Detection(cam, [100,100,110,110], 0.9, 0)])` 3 times, so the track is confirmed (`confirmation_frames=3`).
  - `test_update_without_detections_drops_track_past_max_coast`: `t = BallTracker(max_coast=2)`; `confirmed(t)`; `t.update(0, [])` twice returns one detection each time, with `status == "coasting"`. The third `t.update(0, [])` returns `[]`.
  - `test_predict_drops_track_past_max_coast`: the same, but with `t.predict(0)`. Third call `== []`.
  - `test_update_with_far_detection_drops_old_track`: `confirmed(t)`, then call `t.update(0, [Detection(0, [900,900,910,910], 0.9, 0)])` 3 times (it is more than `max_distance` away, so it never matches). The old track's `track_id` must not be in the third result.
- [ ] **Step 2:** `$P -m pytest tests/test_ball_tracker.py -q`. Expected: the 3 drop tests FAIL; the stale track comes back with `status "coasting"`.
- [ ] **Step 3:** Make `_remove_dead` return the new list. At the three call sites, rebind: `tracks = self._remove_dead(cam_id)`.
- [ ] **Step 4:** `$P -m pytest tests/test_ball_tracker.py -q`. Expected: PASS. Then run the core suite. Expected: 335 passed.
- [ ] **Step 5:** Commit: `fix(detect): tracker no longer returns a track in the tick it is removed`.

### Task 2: Delete dead code

**Files:** `linecaller/live/{main,camera_controller,stream_receiver,display_manager,camera_discovery,command_handler}.py`, `linecaller/core/calibration.py`, `linecaller/core/rig.py`, `linecaller/detect/ball_detector.py`, `docs/roadmap.md`.

Delete these. Before deleting each one, confirm with `grep -rn --include=*.py <name> linecaller app/server tests eval` that it is used only at its own definition. That check was run while writing this plan:
- `live/main.py`: the `_GAIN_*`/`_EXPOSURE_*` attributes (:79-86), `_selected_camera`, the `_gain`/`_exposure` seeding (:187-189), `_adjust_gain`, `_adjust_exposure`, `_get_target_cameras` (:335-366), `_resolve_model_path` (:60) and its call (use `config.model_path` directly), the unused `handle_stdin_cmd` import (:23).
- `live/camera_controller.py`: `set_gain`, `set_exposure`, `_send_with_retry`, `quit_cameras`, and the constants at :7-10 if nothing else uses them.
- `live/stream_receiver.py`: `read_next_frame` (the abstract method and both implementations), `get_frame_count`, `MultiStreamReceiver.get_all_frames` and `get_camera_count` (remove their use from the module's `__main__` block too), the `frame_callback` parameter and attribute (never passed).
- `live/display_manager.py`: `OpenCVDisplayManager`. `live/camera_discovery.py`: `get_camera_by_id`. `live/command_handler.py`: `handle_stdin_cmd`.
- `core/calibration.py`: `distort` (:65). Keep `_distort`. `core/rig.py`: `Rig.by_position`. `detect/ball_detector.py`: `_tick_count` and the commented-out `imgsz` line (:25).

**Ruling:** keep `AppState.INIT`. The audit listed it as unused, but `main.py:69` assigns it.

- [ ] **Step 1:** Make the deletions.
- [ ] **Step 2:** Import check: `$P -c "import importlib,pkgutil,linecaller.live as p; [importlib.import_module(m.name) for m in pkgutil.walk_packages(p.__path__, 'linecaller.live.')]"` and `$P -m linecaller.live.main --help`. Expected: no error.
- [ ] **Step 3:** `ruff check --select F401,F841 linecaller/live linecaller/core/calibration.py linecaller/core/rig.py linecaller/detect/ball_detector.py`. Expected: nothing the deletions introduced; remove any imports they leave unused.
- [ ] **Step 4:** In the roadmap's "retire `live/main.py`" item, add one line: "Gain/exposure keys were removed as dead code on 2026-12-10; re-add them in the app if needed."
- [ ] **Step 5:** Core suite. Expected: 335 passed. Commit: `refactor: delete unreachable live-app code and unused helpers`.

### Task 3: Delete superseded tools

**Files:** Delete `linecaller/tools/{label_bounces,find_bounces,timeline,ball_count_scan}.py`. Modify `docs/roadmap.md:108`, `linecaller/README.md:55`, `docs/architecture-review-2026-12-08.md:57,103`.

**Ruling:** keep `fps_probe.py`. It measures on-Pi frame rate, which is the check the coming 60 fps recordings need. Leave `docs/history/` and old plans and specs alone, because they are historical records.

- [ ] **Step 1:** `git rm` the four files. Fix the three current docs: drop the names, or mark them as "deleted 2026-12-10, superseded by review_calls".
- [ ] **Step 2:** `scripts/check_docs.sh`. Expected: exit 0. Core suite. Expected: 335 passed.
- [ ] **Step 3:** Commit: `chore(tools): delete tools superseded by review_calls`.

### Task 4: One name for the default frame rate; clean_rallies reads the take's rate

**Files:** `linecaller/calls/{bounce_2d,line_judge,clean_rallies,stream_motion,stream_rallies,replay}.py`, `linecaller/tools/process_take.py:39`, `linecaller/testing.py:56`. Test: `tests/test_clean_rallies.py`.

**Ruling:** default `fps=TUNED_FPS` (from `linecaller.core.timebase`) instead of making fps required. There are about 90 call sites, mostly tests, that rely on the default. Making it required means a lot of churn for a value that already equals 30. The real protection is that every entry point passes the take's rate (`call_lines.run` and `process_take` already do), and Step 1 adds that for clean_rallies. If wrong, a future caller can still forget fps silently; the fix then is to make it required.

- [ ] **Step 1: Failing test** in `tests/test_clean_rallies.py`: `test_main_without_fps_uses_take_rate`. Build a take dir in tmp with `analysis/detections.csv`, using the smallest valid detections the existing tests already build. Monkeypatch `clean_rallies.take_fps` to record its argument and return `60.0`. Run `main()` with `sys.argv = ["clean_rallies", str(take / "analysis")]`. Assert it was called with `take`, and that `rallies.csv`'s `start_s` uses 60 fps: one rally starting at frame 120 gives `start_s == 2.0`.
- [ ] **Step 2:** Run it. Expected: FAIL (take_fps is not called; it falls back to 30).
- [ ] **Step 3:** `clean_rallies.main`: `fps = float(sys.argv[2]) if len(sys.argv) > 2 else take_fps(sim.parent)`. Update the usage line (:13) to `[fps, default: read from the take's videos]`.
- [ ] **Step 4:** Replace every `fps=30.0` / `fps: float = 30.0` default listed in the audit with `TUNED_FPS`: bounce_2d :128,198,283,288,332,354; line_judge :191,226; clean_rallies :45,58,80; stream_motion :22; stream_rallies :34; replay :42 (`Announced.fps`), :50; process_take :39; testing :56. Afterwards, `grep -rn "fps[:a-z ]*= *30" linecaller` should list only `live/main.py:39 display_fps` (the display refresh rate, not the take rate).
- [ ] **Step 5:** Core suite. Expected: 336 passed. Commit: `refactor(calls): default fps is TUNED_FPS; clean_rallies reads the take's rate`.

### Task 5: Schema docs match the code

**Files:** `linecaller/core/schema.py:57-58`, `linecaller/calls/bounce_2d.py:8`.

This is a doc-only change, so it has no test (ruling: a test that asserts docstring text proves nothing).
- `agree_offset`: unit `"frames"`, description `"frame offset (f - t) of the frame where the agreeing cameras are closest"`.
- `signed_distance`: description `"signed distance to the in-play boundary for the mode; negative is inside"`.
- bounce_2d docstring: `"Does not depend on court.py or calibration.py; uses timebase to scale its settings for the take's fps."`

- [ ] **Step 1:** Check against `line_judge.agreement` (:119) that the offset really is `f - t`, then edit. Core suite. Expected: 336 passed.
- [ ] **Step 2:** Commit: `docs(schema): agree_offset is in frames; signed_distance is to the in-play boundary`.

### Task 6: FastAPI exception handlers for TakeNotFound and RunBusy

**Files:** `app/server/lineapp/main.py` (inside `create_app`), `app/server/lineapp/routers/{runs,settings,cameras}.py`. Test: `app/server/tests/test_errors.py` (new).

**Ruling:** global handlers only for `takes.TakeNotFound` (404, `detail=f"{exc.args[0]}: take not found"`) and `runs.RunBusy` (409, `detail=str(exc)`). Keep `ValueError → 422` local (`calibration._call`, runs :70/:125). A global ValueError handler would turn real bugs into 422 instead of 500.

- [ ] **Step 1: Failing tests** in `test_errors.py`. Build the app the way the existing tests do (see `conftest.py`). Add throwaway routes on it that raise `TakeNotFound("2026-01-01/00-00-00")` and `RunBusy("a run is running")`. Assert 404 with `{"detail": "2026-01-01/00-00-00: take not found"}`, and 409 with `{"detail": "a run is running"}`.
- [ ] **Step 2:** Run them. Expected: FAIL (an unhandled exception, so 500 / raised).
- [ ] **Step 3:** Register both handlers in `create_app` with `@app.exception_handler(...)` returning `JSONResponse`. Remove the matching `try/except` blocks at runs.py :62-65, :116; settings.py :35-36; cameras.py :24-25. Leave `settings.py:17` alone (it builds a view, it is not a route).
- [ ] **Step 4:** Server suite. Expected: 70 passed. The existing route tests still see the same codes and text.
- [ ] **Step 5:** Commit: `refactor(server): one exception handler each for TakeNotFound and RunBusy`.

### Task 7: Imports, then one indentation style

**Files:** every Python file under `linecaller/`, `tests/`, `eval/`, `app/server/`, plus `pyproject.toml` and the new `.git-blame-ignore-revs`.

- [ ] **Step 1:** Remove the stale `# noqa: E402` markers. Keep the one in `call_lines.py` after `matplotlib.use(...)`. Then run `ruff check --select I --fix linecaller tests eval app/server`. Run `ruff check --select E402,I linecaller tests eval app/server`. Expected: only the call_lines lines, which keep their noqa. Both suites pass. Commit: `style: sort imports, drop stale noqa E402`.
- [ ] **Step 2:** Set `[tool.ruff]` in `pyproject.toml` to `indent-width = 4` and `line-length = 120` (user's choice: 4 spaces for Python, 2 for JS/TS). Add a root `.editorconfig`: `root = true`; `[*]` `indent_style = space`, `end_of_line = lf`, `insert_final_newline = true`; `[*.py]` `indent_size = 4`; `[*.{ts,tsx,js,jsx,json,css,html}]` `indent_size = 2`. The web code is already all 2-space, so it needs no reformat. Run `ruff format linecaller tests eval app/server`. Both suites pass (ruff format keeps the AST). Commit: `style: ruff format (4-space Python indent) and .editorconfig`.
- [ ] **Step 3:** Create `.git-blame-ignore-revs` with the Step 2 commit hash and a comment. Run `git config blame.ignoreRevsFile .git-blame-ignore-revs`. Commit: `chore: ignore the format commit in git blame`.

### Task 8: Final check

- [ ] Both suites green (core 336, server 70). `cd app/web && npx vitest run` → 76 (nothing there changed). `scripts/check_docs.sh` exits 0. Then the final review per the execution skill.
