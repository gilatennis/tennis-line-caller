# `linecaller` Package Conversion Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the loose `processing/` folder into an installable Python package named `linecaller`, so the app, the command-line tools, eval and the tests import it by name and every `sys.path` hack goes away. Calls must not change.

**Architecture:** `processing/` is renamed to `linecaller/` at the repo root (flat layout, next to `app/` and `eval/`), split into subpackages by job: `core`, `detect`, `calls`, `live`, `tools`. The existing root `pyproject.toml` (already editable-installed in the tennis env) gains the package, its dependencies and console scripts. Dependencies point one way: `tools` and `app` → `calls`/`detect`/`live` → `core`; `core` imports nothing above it, and nothing in `linecaller` imports `lineapp`. A test enforces that.

**Tech Stack:** Python 3.11 (pyenv env `tennis-analysis-env`), setuptools editable install, pytest 9 + pytest-timeout.

**Spec:** none written. This plan follows the conversation of 2026-12-10, where the user accepted "keep the core out of `app/server`; make it an installable package instead" and asked for a better name than `processing`. Rulings without a spec are provisional.

## Global Constraints

- **No behaviour change.** `replay_take --source cache` on takes `2026-09-15/10-58-29`, `2026-09-15/11-05-57`, `2026-09-15/11-18-43` must produce `analysis/replay/calls.csv` byte-identical to the baseline saved before Task 1.
- Never run `process_take.py` or `call_lines.py` on the three labelled takes (they overwrite `analysis/calls.csv`). `replay_take` is allowed: it writes `analysis/replay/`.
- Never use take `2026-09-15/09-20-36`.
- Python: `~/.pyenv/versions/tennis-analysis-env/bin/python`. Reinstall with `~/.pyenv/versions/tennis-analysis-env/bin/pip install -e .` from the repo root after any `pyproject.toml` change.
- Use `git mv` for every move, so `git log --follow` keeps history.
- Imports are absolute: `from linecaller.core import court`, `from linecaller.calls.line_judge import BounceCall`. No relative imports, no `sys.path` edits anywhere in `linecaller/`, `tests/`, `eval/`, `app/server/`.
- Repo locations (`cameras.json`, `recordings/`, `calibration/`, `eval/`, model weights) come only from `linecaller/paths.py`. No `Path(__file__).parents[N]` outside that file.
- Keep each file's existing indentation style; don't reformat.
- Local branch `refactor/linecaller-package` off `master`. Do not push.

## Target layout

```
pyproject.toml                    # root, already exists: gains linecaller
linecaller/
  __init__.py                     # empty
  paths.py                        # REPO_ROOT, CAMERAS_JSON, RECORDINGS, CALIBRATION, EVAL_DIR, MODEL_WEIGHTS
  core/      court, calibration, calib_session, court_draw, rig, timebase, schema, match_settings, eval_labels
  detect/    ball_detector, ball_tracker, detection_types, offline_detect
  calls/     clean_rallies, bounce_2d, line_judge, call_lines, replay, replay_session, stream_motion, stream_rallies
  live/      main, app_state, command_handler, camera_discovery, camera_controller, camera_status, status_server,
             stream_receiver, stream_pipeline, synchronizer, sei_timestamp, display_manager, recorder,
             simulation, ntp_server, bandwidth_monitor
  tools/     process_take, replay_take, calibrate_court, review_calls, label_bounces, render_demo, compare_calls,
             migrate_take_json, find_bounces, timeline, ball_count_scan, fps_probe, run_eval (from eval/)
  scripts/   bench_yolo, test_ball_detection, test_preprocessing   (detector experiments, unchanged)
  README.md, requirements.txt, pyrightconfig.json
tests/                            # was processing/test_*.py; app tests stay in app/server/tests
  conftest.py                     # empty marker is fine
  replay_fixtures.py, test_helpers_calibration.py
  test_*.py
eval/                             # data only now: bounces.json, report.md
```

Every subpackage gets an empty `__init__.py`. `processing/scripts/__init__.py` moves with the folder.

## Review Focus

1. **A module that is run as a script and also imported** (`clean_rallies`, `call_lines`, `offline_detect`, `render_demo`): `python -m linecaller.calls.clean_rallies <dir> 60` must still work, and importing it must not run anything.
2. **String references to module paths:** `process_take`'s list of files it uses to decide what's out of date, `test_process_take`'s `touch(self.code / "line_judge.py")`, and the subprocess calls in `test_clean_rallies` and `test_process_take`. A missed one passes silently, so `process_take` stops noticing code changes.
3. **Running from a directory other than the repo root:** `cd /tmp && python -m linecaller.tools.replay_take 2026-09-15/11-05-57 --quiet` must find `recordings/` and `cameras.json`.
4. **The app server started the way the docs say** (`cd app/server && python -m lineapp`) imports `linecaller` without a `sys.path` line.
5. **A stale `__pycache__` or leftover `processing/` folder** hiding a missed import: after the move, `processing/` must not exist, so a missed import fails loudly.

---

### Task 1: Move into the `linecaller` package

**Files:**
- Move (`git mv`): every file in `processing/` to the layout above; `processing/test_*.py`, `replay_fixtures.py`, `test_helpers_calibration.py` → `tests/`; `eval/run_eval.py` → `linecaller/tools/run_eval.py`
- Create: `linecaller/__init__.py`, `linecaller/{core,detect,calls,live,tools}/__init__.py`, `linecaller/paths.py`, `tests/conftest.py`
- Modify: `pyproject.toml`; every moved `.py` (imports, root paths, `sys.path` lines)

**Interfaces:**
- Produces `linecaller/paths.py`:
  - `REPO_ROOT: Path`, the repo root: `Path(__file__).resolve().parents[1]`
  - `CAMERAS_JSON = REPO_ROOT / "cameras.json"`
  - `RECORDINGS = REPO_ROOT / "recordings"`
  - `CALIBRATION = REPO_ROOT / "calibration"`
  - `EVAL_DIR = REPO_ROOT / "eval"`
  - `MODEL_WEIGHTS = REPO_ROOT / "models" / "ball_detection" / "weights" / "best.pt"`
- Produces the module map: old flat name → new dotted path, exactly as in "Target layout". Later tasks use these paths.

- [ ] **Step 1: Save the baseline.** Copy the three baseline files from the old workspace and re-check that they still match the current code:

```bash
W=$(bash <sdd-workspace script> docs/superpowers/plans/2026-12-10-linecaller-package.md)
mkdir -p $W/baseline && cp .superpowers/sdd/2026-12-09-operator-app/baseline/*.replay.csv $W/baseline/
for t in 10-58-29 11-05-57 11-18-43; do
  ~/.pyenv/versions/tennis-analysis-env/bin/python processing/tools/replay_take.py 2026-09-15/$t --quiet >/dev/null
  cmp recordings/2026-09-15/$t/analysis/replay/calls.csv $W/baseline/$t.replay.csv && echo "$t same"
done
~/.pyenv/versions/tennis-analysis-env/bin/python -m pytest processing -q 2>&1 | tail -1 > $W/baseline/pytest.txt
```
Expected: `10-58-29 same`, `11-05-57 same`, `11-18-43 same`; pytest summary `320 passed` (record the exact line). If a take differs, copy today's file in as the baseline instead and note it in the ledger: the master code is the reference.

- [ ] **Step 2: Write the failing test** `tests/test_package.py` (create `tests/` first; it will fail because `linecaller` doesn't exist):

```python
import importlib, pathlib, subprocess, sys
import linecaller.paths as paths

def test_paths_point_at_repo():
  assert (paths.REPO_ROOT / "cameras.json") == paths.CAMERAS_JSON
  assert paths.CAMERAS_JSON.is_file()
  assert (paths.REPO_ROOT / "linecaller" / "paths.py").is_file()

def test_every_module_imports():
  # sei_timestamp, stream_receiver, display_manager need gi/pygame: still must import in this env
  root = paths.REPO_ROOT / "linecaller"
  for f in root.rglob("*.py"):
    if "scripts" in f.parts: continue
    mod = ".".join(f.relative_to(paths.REPO_ROOT).with_suffix("").parts)
    importlib.import_module(mod.removesuffix(".__init__"))

def test_no_processing_folder_left():
  assert not (paths.REPO_ROOT / "processing").exists()

def test_package_runs_from_another_directory(tmp_path):
  r = subprocess.run([sys.executable, "-c", "import linecaller.core.rig as r; print(r._DEFAULT_PATH)"],
                     cwd=tmp_path, capture_output=True, text=True)
  assert r.returncode == 0, r.stderr
  assert r.stdout.strip() == str(paths.CAMERAS_JSON)
```

- [ ] **Step 3: Run it to watch it fail.** `~/.pyenv/versions/tennis-analysis-env/bin/python -m pytest tests/test_package.py -q` → Expected: `ModuleNotFoundError: No module named 'linecaller'`.

- [ ] **Step 4: Move the files** with `git mv` as listed in Files, then create the `__init__.py` files and `paths.py`.

- [ ] **Step 5: Rewrite imports with a throwaway codemod** kept in the plan workspace, not committed. For each name in the module map, rewrite across `linecaller/`, `tests/`, `app/server/`:
  - `import X` → `from linecaller.<sub> import X`
  - `import X as Y` → `from linecaller.<sub> import X as Y`
  - `from X import a, b` → `from linecaller.<sub>.X import a, b`
  - test helpers: `import replay_fixtures` / `test_helpers_calibration` / `test_bounce_2d` / `test_line_judge` / `test_call_lines` (tests import each other) → `from tests import …`, which needs `tests/__init__.py`. Create it.

  Only match whole module names at the start of an import statement (a name like `court` must not touch `court_draw`). Then delete every `sys.path.insert` / `sys.path.append` line and the now-unused `sys`/`os` imports they needed.

- [ ] **Step 6: Replace root-path computations** with `linecaller.paths`:
  - `rig._DEFAULT_PATH`, `camera_status`/`status_server` `default_cfg` → `paths.CAMERAS_JSON`
  - `eval_labels` default → `paths.EVAL_DIR / "bounces.json"`
  - `main.PROJECT_ROOT` / `DEFAULT_MODEL_PATH`, `ball_count_scan` (hard-coded `/home/kevin/...`) → `paths.REPO_ROOT` / `paths.MODEL_WEIGHTS`
  - each tool's `ROOT = Path(__file__).resolve().parents[2]` → `from linecaller.paths import REPO_ROOT as ROOT`
  - `run_eval.ROOT` → `paths.REPO_ROOT`
  - the tests that build paths from `__file__` (`test_schema`, `test_clean_rallies`, `test_process_take`) → `paths.REPO_ROOT`

- [ ] **Step 6b: Stop `tools/timeline.py` running on import.** It is the only tool with top-level script code. Wrap that code in `def main():` with an `if __name__ == "__main__": main()` guard, so `test_every_module_imports` can import it. No other change.

- [ ] **Step 7: Fix string references to module files** (Review Focus 2):
  - `process_take`: run steps as `[sys.executable, "-m", "linecaller.detect.offline_detect", ...]`, `-m linecaller.calls.clean_rallies`, `-m linecaller.calls.call_lines`, `-m linecaller.tools.render_demo`
  - the files it checks for "out of date" come from each module's `__file__` (e.g. `Path(line_judge.__file__)`), not from strings joined to a folder
  - `test_process_take`'s fake code tree follows whatever `process_take` now reads; `test_clean_rallies` and `test_process_take` run the module with `-m` from the repo root

- [ ] **Step 8: Update `pyproject.toml`:**

```toml
[tool.setuptools.packages.find]
include = ["linecaller*", "models*"]

[tool.pytest.ini_options]
testpaths = ["tests"]
```
  - replace the explicit `packages = [...]` list with the `find` block above;
  - merge `linecaller/requirements.txt` into `[project] dependencies` (opencv-python>=4.8.0, numpy>=1.24.0, ultralytics>=8.3.126, filterpy==1.4.5, torch>=2.0.0, requests>=2.28.0, pandas, scipy, matplotlib), and put `PyGObject>=3.44.0`, `pygame==2.6.1` under `[project.optional-dependencies] live = [...]`, then delete `linecaller/requirements.txt`;
  - set `requires-python = ">=3.11"`.

  Reinstall with `pip install -e .`. No timeout for `tests/`: today's processing tests run without one, and some replay tests are slow.

- [ ] **Step 9: Run the package test and the full suite.**
  - `python -m pytest tests -q` → Expected: same count as baseline + 4, all passed.
  - `cd app/server && python -m pytest -q` → Expected: 67 passed (still with the old `pythonpath` lines pointing at `processing/`, they now fail. In that case do the minimal Task 3 change here: in `app/server/pytest.ini` set `pythonpath = .` and rewrite the app imports, and note it in the ledger.)

- [ ] **Step 10: Verify byte-identical calls** from a different working directory:

```bash
cd /tmp && for t in 10-58-29 11-05-57 11-18-43; do
  ~/.pyenv/versions/tennis-analysis-env/bin/python -m linecaller.tools.replay_take 2026-09-15/$t --quiet >/dev/null
  cmp ~/projects/tennis-line-caller/recordings/2026-09-15/$t/analysis/replay/calls.csv $W/baseline/$t.replay.csv && echo "$t same"
done
```
Expected: three `same` lines.

- [ ] **Step 11: Commit.** `git add -A linecaller tests eval pyproject.toml app/server && git commit -m "refactor: processing/ becomes the installable linecaller package"`. Before committing, check with `git status` that no `__pycache__` or recordings are staged.

### Task 2: Guard the layout with tests

**Files:**
- Create: `tests/test_architecture.py`

**Interfaces:**
- Consumes: the module map and `linecaller.paths` from Task 1.

- [ ] **Step 1: Write the tests.** Parse each `.py` under `linecaller/` with `ast`, collect the absolute `linecaller.*` imports per module, and assert:
  - `test_no_sys_path_edits`: no `sys.path.insert`/`sys.path.append` call appears in any `.py` under `linecaller/`, `tests/`, `eval/`, `app/server/lineapp/`
  - `test_core_imports_only_core`: modules in `linecaller.core` import no `linecaller.detect|calls|live|tools`
  - `test_calls_and_detect_do_not_import_live_or_tools`: `linecaller.calls.*` and `linecaller.detect.*` import nothing from `linecaller.live` or `linecaller.tools`
  - `test_nothing_imports_the_app`: no module under `linecaller/` imports `lineapp`
  - `test_repo_paths_only_in_paths_module`: the text `parents[` and `"/home/` appear in no `linecaller/` file except `paths.py`

- [ ] **Step 2: Prove each rule can fail.** For each test, temporarily add one offending line (e.g. `import linecaller.tools.process_take` in `core/court.py`), run `python -m pytest tests/test_architecture.py -q`, and see that exact test fail; then remove the line. Note the five red runs in the report.

  If a rule fails on the real code (e.g. `calls.replay_session` imports `detect.offline_detect`, which is allowed, or `detect` turns out to need `calls`), don't weaken the rule silently: move the shared function down to the lower layer if it's small; otherwise rule on it in the ledger and allow that one edge by name in the test.

- [ ] **Step 3: Run** `python -m pytest tests -q` → Expected: all pass.

- [ ] **Step 4: Commit.** `git commit -m "test: enforce linecaller layering and no sys.path edits"`

### Task 3: App server and console scripts

**Files:**
- Modify: `app/server/lineapp/__init__.py` (remove the path loop and `REPO_ROOT`; get it from `linecaller.paths`), `app/server/pytest.ini` (`pythonpath = .`), app modules that import core modules or `REPO_ROOT`, `pyproject.toml`

**Interfaces:**
- Produces console scripts in `[project.scripts]` (keep the two existing ones):
  - `process-take = "linecaller.tools.process_take:main"`
  - `replay-take = "linecaller.tools.replay_take:main"`
  - `calibrate-court = "linecaller.tools.calibrate_court:main"`
  - `review-calls = "linecaller.tools.review_calls:main"`
  - `run-eval = "linecaller.tools.run_eval:main"`

- [ ] **Step 1: Write the failing tests.**
  - In `app/server/tests/test_health.py` (or a new `test_imports.py`): importing `lineapp` must not change `sys.path`. Compare `list(sys.path)` before and after `importlib.reload(lineapp)`.
  - In `tests/test_package.py`: `test_console_scripts_installed` — for each of the five names, `shutil.which(name)` is under the env's `bin/`, and `subprocess.run([name, "--help"])` returns 0.

- [ ] **Step 2: Run them to watch them fail** → Expected: the `sys.path` test fails (if Task 1 didn't already do it), `which` returns None.

- [ ] **Step 3: Implement.** Make the app changes, add the scripts, reinstall with `pip install -e .`. `run_eval.main(argv=None)` already fits. Check that each `main()` takes no required argument.

- [ ] **Step 4: Run all three suites.**
  - `python -m pytest tests -q` → all pass
  - `cd app/server && python -m pytest -q` → all pass
  - `cd app/web && npx vitest run` → 50 passed

  Start the app on a spare port (`cd app/server && python -m lineapp --port 8101`), fetch `/api/health` and `/api/takes`, and stop it. Expected: both return 200, and the takes list includes `2026-09-15/11-05-57`. The running app on 8100 is left alone.

- [ ] **Step 5: Commit.** `git commit -m "refactor(app): import linecaller as a package; add console scripts"`

### Task 4: Docs and scripts

**Files:**
- Modify: `README.md`, `docs/architecture.md`, `docs/line-calling.md`, `docs/roadmap.md`, `docs/camera-positions.md`, `docs/pi-setup.md`, `docs/preprocessing-findings.md`, `docs/cpu-pre-filter-plan.md`, `docs/frame-accurate-sync.md`, `models/ball_detection/README.md`, `linecaller/README.md`, `scripts/deploy_cameras_cpp.sh`, `scripts/check_docs.sh` (if it lists paths), `linecaller/pyrightconfig.json` (move to root `pyproject.toml [tool.pyright]`, which already exists, and delete the file)
- Leave alone: `docs/history/**` and `docs/superpowers/**` (dated records of past work)

- [ ] **Step 1: Find references.** `grep -rn "processing/\|processing\b" <the files above>`, and for each command line in a doc, write the new form:
  - `python processing/tools/X.py ARGS` → `python -m linecaller.tools.X ARGS`, or the console script where Task 3 made one (`process-take ARGS`)
  - `pytest processing` → `pytest` (from the repo root)
  - module paths in prose (`processing/line_judge.py`) → `linecaller/calls/line_judge.py`
  - `scripts/deploy_cameras_cpp.sh` → `python3 -m linecaller.live.camera_status` with `PYTHONPATH` unchanged; the Pis don't need it, it runs on this machine where the package is installed

- [ ] **Step 2: Add a short "Code layout" section** to `docs/architecture.md`: the five subpackages, one line each, the layering rule (tools/app → calls/detect/live → core, enforced by `tests/test_architecture.py`), and the one-time setup `pip install -e .`.

- [ ] **Step 3: Verify.**
  - `scripts/check_docs.sh` → exits 0
  - `grep -rn "processing/" README.md docs/*.md models scripts linecaller | grep -v history` → no hits, except deliberate mentions of the old name in the "Code layout" section
  - run two documented commands as written: `process-take 2099-01-01/none --dry-run` (expect a clean "no such take" error, not an import error) and `replay-take --help`

- [ ] **Step 4: Commit.** `git commit -m "docs: linecaller package paths and code layout"`
