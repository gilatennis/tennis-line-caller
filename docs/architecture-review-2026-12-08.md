# Offline pipeline: architecture and code-quality review (2026-12-08)

**Scope:** the offline line-calling pipeline (videos to calls), plus its review and scoring tools. The live capture side (`main.py`, `stream_*`, `synchronizer`, camera control) is out of scope.

**Method:**
- Read the code.
- Wrote an AST metrics script: lines per file, function length, an approximate cyclomatic complexity, and the share of functions with docstrings and type hints.
- Mapped which modules import which.
- Checked test presence for each module.

`radon` and `coverage` aren't installed, so the complexity figures are approximate and there's no line-coverage number.

## How the pipeline is built

```
camera_*.mp4 ─ offline_detect ─▶ detections.csv ─ clean_rallies ─▶ moving / rallies / static_spots.csv
   (ball_detector + ball_tracker)                                          │
calibration/<date>/cam*.json, take.json ──▶ call_lines (bounce_2d → line_judge) ─▶ calls.csv, court_map.png
                                                                          │
                                   render_demo ─▶ demo.mp4    review_calls ─▶ eval/bounces.json ─ run_eval ─▶ eval/report.md
process_take.py orchestrates detect → clean → calls → render, skipping stages whose outputs are already up to date
```

Stages run as separate scripts and pass CSV files to each other. The core logic is in importable modules with no side effects:
- `court.py`: geometry
- `calibration.py`: projection
- `bounce_2d.py`: 2D bounce detection
- `line_judge.py`: fusion and calls
- `match_settings.py`: per-take settings

The scripts in `tools/` are thin wrappers around these. That's a sound shape: each stage can be rerun, inspected and tested on its own.

## Scores (1–5)

| | Score | Why |
|---|---|---|
| Clarity | **3.5** | Clear names, a good module split, and the tuning history recorded next to the constants. Held back by thin documentation in places and units hidden in names. |
| Modularity | **3** | The core is pure and layered. But tools import other tools, the camera rig is hard-coded in several places, and the data contracts between stages are implicit. |
| Maintainability | **3** | 217 tests, and all the decision logic is tested. But the detector and tracker are untested, two code styles are mixed, there are path workarounds, and some scripts are left over. |

## Measurements

| File | Lines | Longest function (lines) | Max complexity | Docstrings | Type hints |
|---|---|---|---|---|---|
| bounce_2d.py | 292 | link_tracks 71 | 27 | 66% | 33% |
| line_judge.py | 223 | judge 48 | 25 | 25% | 0% |
| calibration.py | 286 | fit_calibration 71 | 21 | 13% | 0% |
| clean_rallies.py | 152 | main 55 | 17 | 57% | 0% |
| call_lines.py | 179 | run 43 | 12 | 25% | 0% |
| review_calls.py | 394 | make_server 102 | 35 | 30% | 0% |
| calibrate_court.py | 354 | make_handler 127 | 40 | 26% | 0% |
| render_demo.py | 204 | render 67 | 23 | 10% | 0% |
| run_eval.py | 278 | score 49 | 23 | 38% | 0% |
| ball_tracker.py | 258 | update 93 | 33 | 0% | 100% |

- **Tests:** 3,843 lines of tests against about 8,200 lines of `processing/`, 217 tests in total.
- **Modules with no tests:** `offline_detect`, `ball_detector`, `ball_tracker`, and the older `find_bounces` and `label_bounces` (both deleted 2026-12-10).

## Strengths

1. **Core logic is separate from input/output.** `bounce_2d` doesn't depend on court geometry or calibration; `line_judge` takes plain data. Both are tested in isolation, including edge cases such as stray detections and cameras out of frame.
2. **The orchestrator rebuilds only what's stale**, by comparing file times against inputs and stage code. You can rerun at any stage, and each intermediate file can be inspected.
3. **Settings record where they came from**, for example "Tuned on 2026-09-15/10-58-29, then frozen" and "Picked on … labels (14/18 false out, 0/58 real)". That's rare and valuable.
4. **The evaluation discipline is built into the code.** Labels are matched by time, not event number. Blind first labels are kept. Rejected events are reported separately. Held-out takes are scored once.
5. **Per-take overrides are one file** (`take.json`: `"mode"`, `"camera_moves"`), and they're validated when loaded.

## Problems, worst first

1. **The data contracts between stages are implicit.**
   Fixed 2026-12-09: `schema.py` / `rig.py` / `court_draw.py`.
   - `calls.csv` has 30 columns that nobody defines in one place. `t` is in frames, not seconds; it tripped me up this session.
   - `rallies.csv` lost its header once, crashing the next stage; that's fixed.
   - Every consumer (`review_calls`, `run_eval`, `render_demo`) re-learns the columns.

   **Fix:** a single `schema.py` with the column lists, their units, and `read_calls()`/`read_rallies()` that validate. Rename `t` to `frame_t`, or document it there.
2. **The camera rig is hard-coded.**
   Fixed 2026-12-09: `schema.py` / `rig.py` / `court_draw.py`.
   - `range(6)` appears 10 times across 4 tools, and `N_CAMERAS = 6` is in `match_settings`.
   - "Which half does this camera cover" is decided by `id < 3` in `court.half_of_camera`.
   - The rally thresholds assumed at least 3 cameras until today; a two-camera take produced no output and no error.

   **Fix:** a rig description, for example `cameras.json` (one already exists at the repo root for the live side) mapping each id to a half and a position. Read cameras from it, or from the videos present, instead of `range(6)`.
3. **Tools import other tools.**
   Fixed 2026-12-09: `schema.py` / `rig.py` / `court_draw.py`.
   - `render_demo` and `review_calls` import `draw_court_overlay` from `calibrate_court`, an interactive web tool.
   - `timeline` imports `clean_rallies`.

   **Fix:** move drawing into `processing/court_draw.py` and the rally logic into a module, so that tools only import modules.
4. **Two ball trackers.** `offline_detect` runs `ball_tracker` and writes `track_id`. `clean_rallies` and `bounce_2d` ignore it, and `bounce_2d` re-tracks with its own Kalman filter. The first tracker costs time and adds a column nobody uses, and it's the untested one.

   **Fix:** decide which tracker the offline pipeline uses. If it's `bounce_2d`'s, drop the tracking from `offline_detect`, which also speeds it up.
5. **Settings are scattered and the units are implicit.** Frame-based constants live in 4 files with their units only in comments (`px/frame`, frames). The frame-rate plan fixes the conversion; a shared `settings`/`timebase` module would make the units explicit.
6. **Long, branchy request handlers.** `calibrate_court.make_handler` is 127 lines with complexity 40; `review_calls.make_server` is 102 lines with complexity 35. The HTML is embedded as large string constants.

   **Fix:** split the routes into small functions and move the HTML into `tools/static/`. Low urgency: these are internal tools.
7. **Inconsistent style.**
   - Indentation is 2 spaces in 7 files and 4 in the rest.
   - Some scripts take raw `sys.argv`, others use `argparse`.
   - Each tool computes `ROOT` and adjusts `sys.path` itself. Two tools lack the path line, which the frame-rate plan review caught.

   **Fix:** one formatter (`ruff format`), `argparse` everywhere, and run the tools as `python -m processing.tools.x`, or install the package (`pyproject.toml` already exists) so the path workarounds go away.
8. **Old code and stale docs.**
   - `find_bounces.py` and `label_bounces.py` were superseded by `review_calls`; nothing references them except old plans. (Deleted 2026-12-10.)
   - `docs/architecture.md` was last changed on 2026-12-03 and doesn't mention the offline pipeline.

   **Fix:** delete or archive the old scripts, and add an "Offline pipeline" section, essentially the diagram above.
9. **No type hints in the decision logic** (`line_judge`, `calibration`, `call_lines`), and few docstrings in `calibration` (13%). Adding `BounceCall`-style dataclasses at module boundaries and hints on public functions would help most.

## Suggested order

1. `schema.py` for the stage files (#1). It's the cheapest fix and prevents the most confusion.
2. The rig description (#2), together with the camera-tolerance work. It matters now that you'll record with 3 cameras.
3. Move the shared drawing and rally code into modules (#3), delete the old scripts, and update `architecture.md` (#8).
4. Formatter, `argparse` everywhere, run tools as modules (#7). Mechanical changes that touch every file, so do them in one commit with nothing else.
5. The tracker decision (#4), when someone next works on detection speed.
