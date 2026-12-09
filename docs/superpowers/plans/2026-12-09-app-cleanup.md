# Operator App, Part 1: Targeted Cleanup — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give the line-calling code the four foundations the operator app depends on: a rig read from `cameras.json`, a shared court-drawing module, one definition of the stage files, and one `take.json` per take.

**Architecture:** Three new small modules in `processing/`: `rig.py` (camera id → position → court half, from `cameras.json`), `court_draw.py` (court lines drawn on a frame, moved out of the interactive calibration tool), and `schema.py` (column lists, units and validating readers for `detections.csv`, `moving.csv`, `rallies.csv`, `calls.csv`). Existing callers switch to them. No call changes: every output file stays byte-identical.

**Tech Stack:** Python 3 (`~/.pyenv/versions/tennis-analysis-env/bin/python`), pandas, OpenCV, unittest-style tests run by pytest.

**Spec:** `docs/superpowers/specs/2026-12-09-operator-app-design.md` (decision D12, section 6b "Halves from position, not id", section 9 "one `take.json` per take"). Also `docs/architecture-review-2026-12-08.md` problems #1, #2, #3.

## Global Constraints

- Python: `~/.pyenv/versions/tennis-analysis-env/bin/python`. Test command, from `processing/`: `~/.pyenv/versions/tennis-analysis-env/bin/python -m pytest -q` (279 tests pass at the start).
- **No behaviour change.** After every task, `calls.csv` for `2026-09-15/10-58-29`, `11-05-57`, `11-18-43` (offline, `process_take.py --no-render`) and `analysis/replay/calls.csv` (`replay_take.py --quiet`) are byte-identical to the baseline copies made in Task 0.
- Camera positions always come from `cameras.json` (spec 6b). Calibration files stay keyed by id: `calibration/<date>/cam<id>.json`.
- Never use take `2026-09-15/09-20-36` (a room test; spec 6b).
- New files use 4-space indentation, type hints on public functions, a module docstring.
- Branch: `feat/app-cleanup`, cut from the current `feat/replay-mode` HEAD. Commit per task; never push.

## Review Focus

1. **A rig whose ids are not 0–5, or not in court order** (e.g. ids 1–6, or near cameras numbered 3–5) — halves must follow `position`, and column lists must follow the rig's ids. Pinned in Task 1.
2. **`cameras.json` with a position that is neither NEAR nor FAR** (typo, new camera type) — must fail loudly at load, naming the camera, never silently become "far". Pinned in Task 1.
3. **A stage file missing a column, or with no header** (the empty `rallies.csv` bug of 2026-12-08) — the reader must raise an error naming the file and the missing columns, not a pandas `KeyError` three stages later. Pinned in Task 4.
4. **Old `calls.csv` files without `mode` / `rejected` columns** (made before those existed) — `read_calls` must still load them; only the columns every version has are required. Pinned in Task 4.
5. **Tools run from a different working directory** — `load_rig()` with no argument must find the repo's `cameras.json` from its own file location, not the cwd. Pinned in Task 1.
6. **A take still holding an old `match.json` / `camera_moves.json` after the switch** (an unmigrated copy) — must raise an error naming `migrate_take_json.py`, never be silently ignored (which would quietly score a doubles take as singles). Pinned in Task 5.

---

### Task 0: Baseline

**Files:** none committed.

- [ ] **Step 1: Create the branch and save baseline outputs**

```bash
cd /home/kevin/projects/tennis-line-caller && git switch -c feat/app-cleanup
B=/tmp/claude-1000/s/672213918280/scratchpad/cleanup-baseline; mkdir -p $B
for t in 10-58-29 11-05-57 11-18-43; do
  ~/.pyenv/versions/tennis-analysis-env/bin/python processing/tools/process_take.py 2026-09-15/$t --no-render
  ~/.pyenv/versions/tennis-analysis-env/bin/python processing/tools/replay_take.py 2026-09-15/$t --quiet
  cp recordings/2026-09-15/$t/analysis/calls.csv $B/$t.calls.csv
  cp recordings/2026-09-15/$t/analysis/replay/calls.csv $B/$t.replay.csv
done
```
Expected: all six runs exit 0. `process_take` reports stages up to date or reruns calls only.

- [ ] **Step 2: Write the check script used after every task**

Write `$B/check.sh`: reruns the six commands above, with `process_take.py ... --no-render --from calls` so the calls stage always reruns, then `cmp` each output against its baseline copy and prints `IDENTICAL <take> offline|replay` or `DIFF ...`; exits non-zero on any DIFF.

Run: `bash $B/check.sh`
Expected: six `IDENTICAL` lines.

---

### Task 1: `rig.py` — halves from position

**Files:**
- Create: `processing/rig.py`, `processing/test_rig.py`
- Modify: `processing/court.py:82-83` (delete `half_of_camera`), `processing/line_judge.py` (5 call sites), `processing/replay.py` (4 call sites), `processing/tools/call_lines.py:116`, `processing/tools/review_calls.py:48`, `processing/test_court.py:52-53` (move the test to `test_rig.py`)

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class Camera: id: int; position: str; half: str  # "near" | "far"`
  - `@dataclass(frozen=True) class Rig: cameras: tuple[Camera, ...]` with `ids -> tuple[int, ...]` (sorted), `half_of(camera_id: int) -> str` (raises `KeyError` naming the id if unknown), `by_position() -> dict[str, Camera]`
  - `load_rig(path: str | Path | None = None) -> Rig` — `None` means `<repo root>/cameras.json`, found from `rig.py`'s own location. Cached per path.
  - `half_of_camera(camera_id: int) -> str` — module-level shortcut for `load_rig().half_of(camera_id)`; this is what the old `court.half_of_camera` callers use.
- Rule: `half = "near"` if `"_NEAR"` in position, `"far"` if `"_FAR"` in position (positions are `BASELINE_NEAR`, `NET_NEAR_LEFT`, …); anything else raises `ValueError(f"camera {id}: position {position!r} is neither NEAR nor FAR")`.

- [ ] **Step 1: Write the failing tests** in `processing/test_rig.py`

```python
def test_repo_rig_matches_old_rule(self):
    r = rig.load_rig()
    self.assertEqual(r.ids, (0, 1, 2, 3, 4, 5))
    self.assertEqual([r.half_of(c) for c in r.ids], ["near"] * 3 + ["far"] * 3)

def test_half_follows_position_not_id(self):
    p = self._write([{"id": 1, "position": "BASELINE_FAR"}, {"id": 4, "position": "NET_NEAR_LEFT"}])
    r = rig.load_rig(p)
    self.assertEqual(r.half_of(1), "far")
    self.assertEqual(r.half_of(4), "near")
    self.assertEqual(r.ids, (1, 4))

def test_bad_position_fails_naming_camera(self):
    p = self._write([{"id": 2, "position": "NET_MIDDLE"}])
    with self.assertRaisesRegex(ValueError, "camera 2"):
        rig.load_rig(p)

def test_unknown_camera_id(self):
    with self.assertRaisesRegex(KeyError, "9"):
        rig.load_rig().half_of(9)

def test_default_path_independent_of_cwd(self):
    with tempfile.TemporaryDirectory() as d, _chdir(d):
        self.assertEqual(rig.load_rig().ids, (0, 1, 2, 3, 4, 5))
```
`_write(cams)` writes `{"cameras": [...]}` (extra keys like `hostname` optional) to a temp file and returns its path; `_chdir` is `contextlib.chdir`.

- [ ] **Step 2: Run to verify they fail**

Run: `cd processing && ~/.pyenv/versions/tennis-analysis-env/bin/python -m pytest test_rig.py -q`
Expected: FAIL / error with `ModuleNotFoundError: No module named 'rig'`.

- [ ] **Step 3: Implement `processing/rig.py`** per the Interfaces block. Read only `id` and `position` from each entry; ignore other keys.

- [ ] **Step 4: Run to verify they pass**

Run: `~/.pyenv/versions/tennis-analysis-env/bin/python -m pytest test_rig.py -q`
Expected: 5 passed.

- [ ] **Step 5: Switch callers.** Replace every `court.half_of_camera(` with `rig.half_of_camera(` (add `import rig`) in `line_judge.py`, `replay.py`, `tools/call_lines.py`, `tools/review_calls.py`. Delete `court.half_of_camera` and its test in `test_court.py`.

Run: `grep -rn "court.half_of_camera" processing eval` — Expected: no output.

- [ ] **Step 6: Full suite and identity check**

Run: `~/.pyenv/versions/tennis-analysis-env/bin/python -m pytest -q` — Expected: all pass (279 − 1 moved + 5 new = 283).
Run: `bash $B/check.sh` — Expected: six `IDENTICAL`.

- [ ] **Step 7: Commit**

```bash
git add processing/rig.py processing/test_rig.py processing/court.py processing/test_court.py processing/line_judge.py processing/replay.py processing/tools/call_lines.py processing/tools/review_calls.py
git commit -m "refactor: rig.py reads camera halves from cameras.json positions"
```

---

### Task 2: Rig ids instead of `range(6)`

**Files:**
- Modify: `processing/tools/calibrate_court.py:28`, `processing/tools/call_lines.py:32` (`CAMERAS`), `processing/tools/review_calls.py:92,211,386`, `processing/tools/render_demo.py:100,129,134,156`, `processing/match_settings.py:51,67` (`N_CAMERAS`)
- Test: `processing/test_match_settings.py`

**Interfaces:**
- Consumes: `rig.load_rig().ids` (Task 1).
- Produces: no new names. `CAMERAS` in `calibrate_court` and `call_lines` becomes `rig.load_rig().ids`; `match_settings.N_CAMERAS` is deleted and camera keys in `camera_moves.json` are checked against `rig.load_rig().ids`.

- [ ] **Step 1: Write the failing test** in `test_match_settings.py` (inside the existing camera-moves test class):

```python
def test_rejects_camera_not_in_rig(self):
    # rig has ids 0-5; 6 is not a camera
    (self.take / "camera_moves.json").write_text('{"6": 100}')
    with self.assertRaisesRegex(ValueError, "bad camera '6'"):
        ms.load_camera_moves(self.take)

def test_accepts_rig_ids(self):
    with mock.patch.object(ms.rig, "load_rig", return_value=_rig(1, 7)):
        (self.take / "camera_moves.json").write_text('{"7": 100}')
        self.assertEqual(ms.load_camera_moves(self.take), {7: 100})
```
These go in the existing `TestCameraMoves` class (which imports `match_settings as ms`). `_rig(*ids)` builds `rig.Rig(tuple(rig.Camera(i, "BASELINE_NEAR", "near") for i in ids))`.

- [ ] **Step 2: Run to verify** — the second test fails (`'7'` rejected because `7 >= N_CAMERAS`; `match_settings.rig` doesn't exist yet).

Run: `~/.pyenv/versions/tennis-analysis-env/bin/python -m pytest test_match_settings.py -q`

- [ ] **Step 3: Replace the `range(6)` / `N_CAMERAS` sites** listed above with `rig.load_rig().ids` (import `rig` in each file). Leave `range(6)` in tests that build synthetic six-camera data alone.

- [ ] **Step 4: Verify**

Run: `grep -rn "range(6)\|N_CAMERAS" processing eval --include=*.py | grep -v "/test_"` — Expected: no output.
Run: `~/.pyenv/versions/tennis-analysis-env/bin/python -m pytest -q` — Expected: all pass.
Run: `bash $B/check.sh` — Expected: six `IDENTICAL` (the `x_cam0..x_cam5` columns keep their order because the rig's ids are sorted).

- [ ] **Step 5: Commit**

```bash
git add -u processing && git commit -m "refactor: tools take camera ids from the rig, not range(6)"
```

---

### Task 3: `court_draw.py` — drawing out of the calibration tool

**Files:**
- Create: `processing/court_draw.py`, `processing/test_court_draw.py`
- Modify: `processing/tools/calibrate_court.py:28-71` (remove `draw_court_overlay`, `GREEN`, `RED`; import from `court_draw`), `processing/tools/review_calls.py:36`, `processing/tools/render_demo.py:17`, `processing/test_calibrate_court.py:34-40` (move the drawing test)

**Interfaces:**
- Produces: `court_draw.draw_court_overlay(img: np.ndarray, cal: Calibration, show_clicks: bool = True) -> np.ndarray` — same behaviour as today's `calibrate_court.draw_court_overlay`; `court_draw.LINE_COLOR = (0, 255, 0)`, `court_draw.CLICK_COLOR = (0, 0, 255)`. The app's stills and calibration screen use this in Part 2.

- [ ] **Step 1: Write the failing test** — move `test_draw_court_overlay_draws_lines` from `test_calibrate_court.py` into `test_court_draw.py`, changing only the import to `import court_draw` and the call to `court_draw.draw_court_overlay(...)`. Add:

```python
def test_input_image_untouched(self):
    img = np.zeros((720, 1280, 3), np.uint8)
    court_draw.draw_court_overlay(img, synthetic_cal())
    self.assertEqual(int(img.sum()), 0)
```

- [ ] **Step 2: Run to verify it fails** — `ModuleNotFoundError: No module named 'court_draw'`.

- [ ] **Step 3: Move the function** into `court_draw.py` unchanged apart from 4-space indentation and the colour names; update the three importers.

- [ ] **Step 4: Verify**

Run: `grep -rn "from calibrate_court import\|calibrate_court.draw_court_overlay" processing` — Expected: no output.
Run: `~/.pyenv/versions/tennis-analysis-env/bin/python -m pytest -q` — Expected: all pass.
Run: `bash $B/check.sh` — Expected: six `IDENTICAL`.

- [ ] **Step 5: Commit**

```bash
git add processing/court_draw.py processing/test_court_draw.py -u processing && git commit -m "refactor: court_draw module; tools no longer import calibrate_court"
```

---

### Task 4: `schema.py` — one definition of the stage files

**Files:**
- Create: `processing/schema.py`, `processing/test_schema.py`
- Modify (readers and writers): `processing/tools/clean_rallies.py:102,121` (`RALLY_COLS`, read of `detections.csv`), `processing/tools/call_lines.py:33-54,127-128` (`BASE_COLS`, reads), `processing/tools/replay_take.py:34`, `processing/tools/render_demo.py:93,127`, `processing/tools/review_calls.py:206,385,392`, `processing/tools/compare_calls.py:71-72`, `eval/run_eval.py` (its `calls.csv` read), `processing/replay_fixtures.py:15` (`DET_COLS`)

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class Column: name: str; unit: str; doc: str`
  - `DETECTIONS: tuple[Column, ...]` — `camera_id`, `frame` (frames), `kind`, `cx`, `cy` (px), `conf`, `track_id`
  - `MOVING` — `DETECTIONS` columns (written without `static`)
  - `RALLIES` — `rally`, `start`, `end` (frames, end exclusive), `start_s`, `dur_s` (s), `cams`
  - `CALLS_BASE` — the 18 `BASE_COLS` of `call_lines`, in the same order, each documented. **`t` is documented as "frames since take start, fractional"** (not renamed: `eval/bounces.json` and every tool use `t`).
  - `calls_columns(camera_ids: Iterable[int]) -> list[str]` — `CALLS_BASE` names + `x_cam<i>`, `z_cam<i>` per id, the order `call_lines` writes today.
  - `names(cols) -> list[str]`
  - `class SchemaError(ValueError)`
  - `read_detections(path) -> pd.DataFrame`, `read_moving(path)`, `read_rallies(path)`, `read_calls(path)` — `pd.read_csv` then check required columns; raise `SchemaError(f"{path}: missing columns {missing}")`; an empty file raises `SchemaError(f"{path}: empty file (no header)")`. `read_calls` requires only the columns every historical `calls.csv` has: `event, rally, t, half, cams, x, z, signed_distance, call, flags`.

- [ ] **Step 1: Write the failing tests** in `processing/test_schema.py`

```python
def test_calls_columns_match_call_lines_output(self):
    # the real offline output of a labelled take has exactly these columns, in order
    df = pd.read_csv(TAKE / "analysis/calls.csv", nrows=1)
    self.assertEqual(list(df.columns), schema.calls_columns(range(6)))

def test_missing_column_named(self):
    p = self._csv("rally,start\n0,10\n")
    with self.assertRaisesRegex(schema.SchemaError, r"missing columns \['end'"):
        schema.read_rallies(p)

def test_empty_file(self):
    p = self._csv("")
    with self.assertRaisesRegex(schema.SchemaError, "empty file"):
        schema.read_rallies(p)

def test_old_calls_without_mode_load(self):
    p = self._csv("event,rally,t,half,cams,x,z,signed_distance,call,flags\n0,0,10.0,near,0,1,2,-0.5,IN,\n")
    self.assertEqual(len(schema.read_calls(p)), 1)

def test_t_documented_as_frames(self):
    t = next(c for c in schema.CALLS_BASE if c.name == "t")
    self.assertIn("frames", t.unit)
```
`TAKE = <repo>/recordings/2026-09-15/11-05-57`; skip `test_calls_columns_match_call_lines_output` with `unittest.skipUnless` if that file is absent (MacBook without recordings).

- [ ] **Step 2: Run to verify they fail** — `ModuleNotFoundError: No module named 'schema'`.

- [ ] **Step 3: Implement `processing/schema.py`**, then switch writers to `schema.names(...)` / `schema.calls_columns(rig.load_rig().ids)` and every `pd.read_csv` of a stage file listed above to the matching `schema.read_*`. `review_calls`' existing mode checks stay as they are.

- [ ] **Step 4: Verify**

Run: `grep -rn "BASE_COLS\|RALLY_COLS\|DET_COLS" processing eval --include=*.py | grep -v schema.py` — Expected: no output except imports/uses of `schema`.
Run: `~/.pyenv/versions/tennis-analysis-env/bin/python -m pytest -q` — Expected: all pass.
Run: `bash $B/check.sh` — Expected: six `IDENTICAL`.

- [ ] **Step 5: Docs and commit.** In `docs/architecture-review-2026-12-08.md`, add one line under problems #1, #2, #3: "Fixed 2026-12-09: `schema.py` / `rig.py` / `court_draw.py`." In `docs/line-calling.md`, where `calls.csv` is described, add: "Columns, units and readers: `processing/schema.py` (`t` is in frames)."

```bash
git add processing/schema.py processing/test_schema.py docs/architecture-review-2026-12-08.md docs/line-calling.md -u processing eval
git commit -m "refactor: schema.py defines and validates the stage files"
```

---

### Task 5: `take.json` — one settings file per take

Spec section 9. Replaces `match.json` and `camera_moves.json` with one `take.json`, and adds the `excluded` flag that Part 2's take list will use instead of `recordings/excluded.txt`.

**Files:**
- Modify: `processing/match_settings.py`, `processing/tools/process_take.py` (`stages()`, the `match = [...]` line), `processing/replay_fixtures.py:82`, tests that write `match.json` / `camera_moves.json` (`test_match_settings.py`, `test_call_lines.py`, `test_process_take.py`, `test_review_calls.py`), `docs/line-calling.md:53,70`, `docs/architecture-review-2026-12-08.md:18,65`
- Create: `processing/tools/migrate_take_json.py`, `processing/test_migrate_take_json.py`

**Interfaces:**
- Consumes: `rig.load_rig().ids` (Task 1/2) for validating `camera_moves` keys.
- Produces, in `match_settings`:
  - `TAKE_FILE = "take.json"`; `KEYS = ("mode", "camera_moves", "excluded", "note")`.
  - `load_take(take_dir) -> dict`: `{}` if no file. Raises `ValueError` naming the file for invalid JSON, a non-object, or an unknown key. Raises `ValueError` mentioning `migrate_take_json.py` if `match.json` or `camera_moves.json` exists in the take.
  - `update_take(take_dir, **changes) -> Path`: validates, merges into the existing keys, writes atomically (temp file in the same folder + `os.replace`), 2-space-indented JSON plus newline.
  - Unchanged signatures and results: `load_mode(take_dir, override=None)`, `save_mode(take_dir, mode)` (now via `update_take`), `load_camera_moves(take_dir) -> dict[int, int]` (same validation messages as today, e.g. `bad camera '6'`).
  - New: `is_excluded(take_dir) -> bool`.
  - `FILENAME`, `MOVES_FILENAME` are deleted; callers use `TAKE_FILE`.

- [ ] **Step 1: Write the failing tests** in `test_match_settings.py` (new class `TestTakeFile`, temp take dir as in the existing classes):

```python
def test_missing_file_gives_defaults(self):
    self.assertEqual(ms.load_take(self.take), {})
    self.assertEqual(ms.load_mode(self.take), "singles")
    self.assertEqual(ms.load_camera_moves(self.take), {})
    self.assertFalse(ms.is_excluded(self.take))

def test_reads_all_keys(self):
    (self.take / "take.json").write_text('{"mode": "doubles", "camera_moves": {"0": 1100}, "excluded": true, "note": "x"}')
    self.assertEqual(ms.load_mode(self.take), "doubles")
    self.assertEqual(ms.load_camera_moves(self.take), {0: 1100})
    self.assertTrue(ms.is_excluded(self.take))

def test_unknown_key_rejected(self):
    (self.take / "take.json").write_text('{"mdoe": "doubles"}')
    with self.assertRaisesRegex(ValueError, "mdoe"):
        ms.load_take(self.take)

def test_save_mode_keeps_other_keys(self):
    ms.update_take(self.take, camera_moves={"0": 1100}, note="bumped")
    ms.save_mode(self.take, "doubles")
    self.assertEqual(ms.load_take(self.take), {"camera_moves": {"0": 1100}, "note": "bumped", "mode": "doubles"})

def test_old_files_are_an_error(self):
    for name in ("match.json", "camera_moves.json"):
        with self.subTest(name=name):
            (self.take / name).write_text("{}")
            with self.assertRaisesRegex(ValueError, "migrate_take_json"):
                ms.load_mode(self.take)
            (self.take / name).unlink()

def test_update_leaves_no_temp_file(self):
    ms.update_take(self.take, mode="doubles")
    self.assertEqual(sorted(p.name for p in self.take.iterdir()), ["take.json"])
```
Change existing tests in this file and in `test_call_lines.py`, `test_process_take.py`, `test_review_calls.py` that write `match.json` / `camera_moves.json` to write `take.json` (`{"mode": ...}` / `{"camera_moves": {...}}`) — their assertions stay the same.

- [ ] **Step 2: Run to verify they fail** — `AttributeError: module 'match_settings' has no attribute 'load_take'` (and the converted tests fail because `take.json` isn't read yet).

Run (from `processing/`): `~/.pyenv/versions/tennis-analysis-env/bin/python -m pytest test_match_settings.py test_call_lines.py test_process_take.py test_review_calls.py -q`

- [ ] **Step 3: Implement** the `match_settings` interface above. `load_mode` / `load_camera_moves` read through `load_take`. In `process_take.stages()`, the staleness input becomes `[take / "take.json"]` if it exists. `replay_fixtures` writes moves with `ms.update_take(take, camera_moves=...)`.

- [ ] **Step 4: Run to verify they pass** — same command, all pass.

- [ ] **Step 5: Write the migration tool test** in `test_migrate_take_json.py`:

```python
def test_merges_and_keeps_old_files_as_backup(self):
    # take A: match.json {"mode":"doubles"} + camera_moves.json {"0":1100}; take B: nothing
    migrate_take_json.migrate(self.root)
    self.assertEqual(ms.load_take(self.a), {"mode": "doubles", "camera_moves": {"0": 1100}})
    self.assertFalse((self.a / "match.json").exists())
    self.assertTrue((self.a / "match.json.migrated").exists())
    self.assertFalse((self.b / "take.json").exists())

def test_second_run_changes_nothing(self):
    migrate_take_json.migrate(self.root)
    before = (self.a / "take.json").read_text()
    self.assertEqual(migrate_take_json.migrate(self.root), [])
    self.assertEqual((self.a / "take.json").read_text(), before)

def test_marks_room_test_excluded(self):
    t = self.root / "2026-09-15/09-20-36"; t.mkdir(parents=True)
    migrate_take_json.migrate(self.root)
    self.assertTrue(ms.is_excluded(t))
```
`self.root` is a temp `recordings/` with take folders `<date>/<time>/`.

- [ ] **Step 6: Run to verify they fail** — `ModuleNotFoundError: No module named 'migrate_take_json'`.

- [ ] **Step 7: Implement `processing/tools/migrate_take_json.py`**: `migrate(recordings_root: Path, dry_run: bool = False) -> list[Path]` returns the takes changed. For each `<date>/<time>/` folder: merge old files into `take.json` (via `update_take`, after reading the old files directly, not through `load_take`), rename each old file to `<name>.migrated`. Exclusions: a module constant `EXCLUDED = {"2026-09-15/09-20-36": "room test, wrong camera names; not a tennis court"}` sets `excluded: true` and `note`. CLI: `migrate_take_json.py [--recordings PATH] [--dry-run]`, default `recordings/` beside the repo root, prints one line per changed take.

- [ ] **Step 8: Run to verify they pass**, then the full suite.

Run: `~/.pyenv/versions/tennis-analysis-env/bin/python -m pytest -q` — Expected: all pass.

- [ ] **Step 9: Migrate the real recordings.** First back up: `tar czf $B/take-settings-backup.tgz $(cd recordings && find . -name match.json -o -name camera_moves.json)` run from `recordings/`. Then `--dry-run` (Expected: about 12 takes listed, plus 09-20-36), then the real run.

Run: `find recordings -name match.json -o -name camera_moves.json` — Expected: no output.
Run: `bash $B/check.sh` — Expected: six `IDENTICAL` (11-18-43 still drops cam0 from frame 1100; `process_take` reruns calls because `take.json` is a new input, with identical output).

- [ ] **Step 10: Docs and commit.** `docs/line-calling.md:53,70` and `docs/architecture-review-2026-12-08.md:18,65`: replace `match.json` / `camera_moves.json` with `take.json` and its keys (`"mode"`, `"camera_moves"`), and mention `migrate_take_json.py` once in `line-calling.md`. Run `scripts/check_docs.sh` — Expected: no new broken references.

```bash
git add processing/match_settings.py processing/tools/migrate_take_json.py processing/test_migrate_take_json.py docs/line-calling.md docs/architecture-review-2026-12-08.md -u processing
git commit -m "refactor: one take.json per take replaces match.json and camera_moves.json"
```

---

## Not in this plan (later parts)

- Part 2: the operator app (FastAPI backend, React + TypeScript SPA, SQLite store; its take list skips takes with `"excluded": true` in `take.json`).
- Part 3: the serve rule and the Match / Practice switch in the engine, with re-scoring.
- Part 4: speed work for live cameras.
- Remaining review items (the unused second tracker, style, old scripts, long request handlers).
