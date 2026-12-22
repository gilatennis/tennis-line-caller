# Fake Live Test Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stream recorded takes from fake Pis through the real live-calling path, and check its calls strictly against the trusted pipeline given the same skipped frames.

**Architecture:** Every live run saves what its engine saw (`RunLog`: detections, per-frame searched/skipped, calls). A `fake_pis.py` tool plays one half's Pis on loopback addresses, streaming 60 fps H.264 files (made once by `make_fake60.py`) frame by frame with the Pi's RTP/SEI packetization. `check_fake_live.py` replays the saved detections (engine check), builds the reference from the trusted `analysis/detections.csv` with the same frames and cameras blanked, and compares with `compare_calls.compare`.

**Tech Stack:** Python 3, GStreamer (`rtph264pay`, via `gi`), PyAV, ffmpeg (CLI), pandas, FastAPI app (`app/server/lineapp`), pytest.

**Spec:** `docs/superpowers/specs/2026-12-22-fake-live-test-design.md`

## Global Constraints

- Real-world conditions: fake Pis send each file frame by frame at a steady 60 fps, start to end. No chunks, no pauses, no waiting for the app.
- No test-only modes in live calling; live behaviour is unchanged. The run log is written for every live run.
- Camera moves are not handled anywhere in this work: references are replayed without moves (`LiveSession`, not `ReplaySession`).
- Conversion: 30 → 60 fps by doubling every frame; H.264 baseline, no B-frames, keyframe every 60 frames, 1280×720, about 5 Mbps.
- Capture time of 60 fps frame k: `T0 + k * 10**9 // 60` (integer ns), `T0` on this machine's clock, shared by all cameras of the half. Mapping back always rounds: `k = round((capture_ns - T0) * 60 / 1e9)` (floor division would map k=1 to 0).
- Pass marks for (b): `compare_calls.accepted` (≥ 98% matched, ≤ 2% extra, ≥ 98% same call and rejection). (a) must be exact.
- Keep changes small; reuse the loopback test's RTP/SEI code and `FakePi`'s status reply.

## Review Focus

1. `play` arrives twice at one fake (controller retry, second Start): the stream must not restart or double up — test in Task 4.
2. The run is stopped before the fakes reach the end of the file: the check must use only the take frames the run covered — test in Task 5.
3. A live frame where no camera had an image has no capture time: the frame mapping must ignore it, not crash — test in Task 5.
4. Live frames that do not map to take frames by one constant offset (out of order, a slot lost in sync): the check must report (b) as failed with the spread, not crash or silently pick one — test in Task 5.
5. The check run on a run folder without `calls.csv` (run still going, or crashed): a clear error naming the file — test in Task 5.

---

### Task 1: Run log for live runs

**Files:**
- Create: `linecaller/calls/run_log.py`
- Modify: `linecaller/calls/live_source.py` (`live_frames`)
- Test: `tests/test_run_log.py`, `tests/test_live_source.py`

**Interfaces:**
- Produces:
  - `live_frames(batches, cams, detect, every=2, stats=None, clock_ns=time.time_ns, record=None)`; `record(f: int, capture_ns: int | None, searched: bool, cams: list[int], dets: dict[int, list[tuple[float, float, float]]])` is called once per yielded frame, before the yield. `capture_ns` = largest `capture_ns` among the group's cameras with an image (None if none); `cams` = sorted cameras of `cams` with an image; `dets` = what is yielded (`{}` when skipped).
  - `class RunLog` in `linecaller/calls/run_log.py`:
    - `RunLog(meta: dict)` — nothing written yet.
    - `open(folder: Path) -> None` — creates the folder, writes `run.json` (meta), opens `detections.csv` (columns `schema.names(schema.DETECTIONS)`, `kind="det"`, empty `track_id`) and `frames.csv` (columns `frame,capture_ns,searched,cams`; `searched` 0/1, `cams` space-separated, empty `capture_ns` when None).
    - `frame(f, capture_ns, searched, cams, dets) -> None` — the `record` callback; raises `RuntimeError` if not open.
    - `calls(anns) -> None` — keeps the announcements (objects with `.call`, `.delay_s`, `.emit_frame`).
    - `close() -> None` — writes `calls.csv` = `call_lines._rows([a.call ...])` plus `emit_frame`, `delay_s` columns (as `replay_take.run` does), closes files. Safe to call twice and when never opened.

- [ ] **Step 1: Write the failing tests**

In `tests/test_live_source.py`:
```python
def test_record_sees_every_frame_searched_or_not(self):
    # 2 batches; second batch has 4 kept slots -> 3 skipped, newest searched
    rows = []
    out = list(live_frames(batches, [0, 1], detect, record=lambda *a: rows.append(a)))
    assert [r[0] for r in rows] == [f for f, _ in out]
    assert [r[2] for r in rows] == [True, False, False, False, True]
    assert rows[1][4] == {} and rows[1][3] == [0, 1]   # skipped: cams present, no dets
    assert rows[0][1] == max(capture times of batch 1's group)
```
(Build `batches` with the file's existing `fr(cam, key, capture_ns)` helper and `FakeDetector`.)

In `tests/test_run_log.py`:
```python
def test_run_log_writes_frames_detections_and_calls(tmp_path):
    log = RunLog({"take": "2026-09-15/11-05-57", "half": "near", "mode": "singles", "fps": 30.0, "cameras": [0, 1, 2]})
    log.open(tmp_path / "7")
    log.frame(0, 1_000, True, [0, 1], {0: [(10.0, 20.0, 0.9)]})
    log.frame(1, None, False, [], {})
    log.calls([ann])            # ann: SimpleNamespace(call=<a Call from linecaller.testing fixtures>, delay_s=0.5, emit_frame=30)
    log.close(); log.close()
    d = schema.read_detections(tmp_path / "7" / "detections.csv")
    assert d[["camera_id", "frame", "cx", "cy", "conf"]].values.tolist() == [[0, 0, 10.0, 20.0, 0.9]]
    fr = pd.read_csv(tmp_path / "7" / "frames.csv")
    assert fr.searched.tolist() == [1, 0] and pd.isna(fr.capture_ns[1]) and fr.cams[0] == "0 1"
    c = pd.read_csv(tmp_path / "7" / "calls.csv")
    assert c.delay_s.tolist() == [0.5] and c.emit_frame.tolist() == [30]
    assert json.loads((tmp_path / "7" / "run.json").read_text())["half"] == "near"

def test_run_log_frame_before_open_raises():
    with pytest.raises(RuntimeError):
        RunLog({}).frame(0, None, False, [], {})
```

- [ ] **Step 2: Run them to make sure they fail**

Run: `pytest tests/test_run_log.py tests/test_live_source.py -v`
Expected: FAIL (`ModuleNotFoundError: linecaller.calls.run_log`, `unexpected keyword argument 'record'`)

- [ ] **Step 3: Implement `record` in `live_frames` and `RunLog`**

`RunLog` writes rows as they come (csv module, flush on close) so a crashed run keeps its frames.

- [ ] **Step 4: Run the tests and make sure they pass**

Run: `pytest tests/test_run_log.py tests/test_live_source.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add linecaller/calls/run_log.py linecaller/calls/live_source.py tests/test_run_log.py tests/test_live_source.py
git commit -m "feat(calls): live runs can log what their engine saw (frames, detections, calls)"
```

---

### Task 2: The app saves every live run; camera config override

**Files:**
- Modify: `app/server/lineapp/config.py` (`Paths`), `app/server/lineapp/runs.py` (`start_live`, `_launch`, `_steps`, `_work`), `.gitignore`
- Test: `app/server/tests/test_runs.py`, `app/server/tests/test_config.py` (create)

**Interfaces:**
- Consumes: `RunLog`, `live_frames(..., record=)` (Task 1).
- Produces:
  - `Paths.live_runs: Path` = `root / "app" / "server" / "live-runs"`; run folder = `paths.live_runs / str(run_id)`.
  - `Paths.default()` uses `os.environ["LINEAPP_RIG_FILE"]` for `rig_file` when set (relative paths resolve against the repo root), else `root / "cameras.json"`.
  - `run.json` meta: `{"take", "half", "mode", "fps": 30.0, "cameras": [calibrated half cams], "calib_dir": str}`.
- `_launch(..., run_log=None)`: after the run row exists, `run_log.open(self._paths.live_runs / str(run_id))`; `_steps` calls `run_log.calls(anns)` for each step's announcements; `_work`'s `finally` calls `run_log.close()` before `preview.close()`. Replays pass no log.

- [ ] **Step 1: Write the failing tests**

`app/server/tests/test_config.py`:
```python
def test_rig_file_override(monkeypatch):
    monkeypatch.setenv("LINEAPP_RIG_FILE", "cameras.fake.json")
    assert Paths.default().rig_file == REPO_ROOT / "cameras.fake.json"

def test_rig_file_default(monkeypatch):
    monkeypatch.delenv("LINEAPP_RIG_FILE", raising=False)
    assert Paths.default().rig_file == REPO_ROOT / "cameras.json"
```
`app/server/tests/test_runs.py` (uses the existing `FakeLink`/`make_live`; the `make` fixture's `Paths` gets `live_runs=tmp_path / "live-runs"`):
```python
def test_live_run_saves_its_log(sf, make):
    link = FakeLink([0, 1, 2], [])
    rm, _ = make_live(make, link)
    run_id = rm.start_live(TAKE_ID, "singles", "near")
    rm.wait(5)
    folder = paths.live_runs / str(run_id)   # paths: the Paths the make fixture built
    assert json.loads((folder / "run.json").read_text())["half"] == "near"
    calls = pd.read_csv(folder / "calls.csv")
    assert calls.call.tolist() == ["IN", "OUT"]          # same as the run's stored calls
    assert len(pd.read_csv(folder / "frames.csv")) > 0
```

- [ ] **Step 2: Run them to make sure they fail**

Run: `cd app/server && python -m pytest tests/test_config.py tests/test_runs.py -v`
Expected: FAIL (no `live_runs`, env var ignored)

- [ ] **Step 3: Implement**

Update every place that builds a `Paths` by hand (`app/server/tests/conftest.py`) with `live_runs`. Add `app/server/live-runs/` and `cameras.fake.json` to `.gitignore`.

- [ ] **Step 4: Run all app tests**

Run: `cd app/server && python -m pytest -q`
Expected: all pass

- [ ] **Step 5: Commit**

```bash
git add app/server .gitignore
git commit -m "feat(app): save every live run's frames, detections and calls; LINEAPP_RIG_FILE override"
```

---

### Task 3: 60 fps conversion and the shared RTP sender

**Files:**
- Create: `linecaller/live/rtp_sender.py`, `linecaller/tools/make_fake60.py`
- Modify: `tests/test_record_loopback.py` (use `rtp_sender` instead of its own `_emulate`/`_sei`/`_send`)
- Test: `tests/test_make_fake60.py`, `tests/test_record_loopback.py`

**Interfaces:**
- Produces:
  - `rtp_sender.sei_nal(capture_ns: int) -> bytes` — the timestamp SEI NAL (moved from the loopback test's `_sei`, with `_emulate`).
  - `class RtpH264Sender(host: str, port: int, fps: int = 60)`: `send(au: bytes, capture_ns: int, k: int) -> None` pushes the SEI as its own access unit then the frame, both with pts `k / fps` (the Pi's packetization: the loopback test's `sei_alone=True` path, `rtph264pay pt=106 config-interval=-1 mtu=1400`); `close() -> None` sends end-of-stream and stops the pipeline. Pacing is the caller's job.
  - `make_fake60.convert(mp4: Path, out: Path) -> int` — writes Annex-B H.264 (`.h264`) at 60 fps, returns its frame count. ffmpeg: `-vf fps=60 -c:v libx264 -profile:v baseline -bf 0 -g 60 -b:v 5M -pix_fmt yuv420p -f h264`.
  - CLI: `python -m linecaller.tools.make_fake60 <date>/<time>` converts every `camera_<id>_<pos>.mp4` of the take to `<take>/fake60/camera_<id>_<pos>.h264`; skips files already converted.
- The loopback test's `sei_in_frame` variant keeps its own `h264parse` path (test-only); only the shared pieces move.

- [ ] **Step 1: Write the failing test**

`tests/test_make_fake60.py` (skip if `ffmpeg` is not on PATH):
```python
def test_convert_doubles_frames_without_b_frames(tmp_path):
    src = tmp_path / "camera_0_TEST.mp4"   # 30 frames, 30 fps, 160x120, written with av
    n = make_fake60.convert(src, tmp_path / "out.h264")
    with av.open(str(tmp_path / "out.h264"), format="h264") as c:
        frames = list(c.decode(video=0))
    assert n == len(frames) == 60
    assert all(f.pict_type.name in ("I", "P") for f in frames)
    assert frames[0].key_frame and sum(f.key_frame for f in frames) == 1
```

- [ ] **Step 2: Run it to make sure it fails**

Run: `pytest tests/test_make_fake60.py -v`
Expected: FAIL (`ModuleNotFoundError`)

- [ ] **Step 3: Implement `rtp_sender.py`, `make_fake60.py`; switch the loopback test to `rtp_sender`**

- [ ] **Step 4: Run both tests**

Run: `pytest tests/test_make_fake60.py tests/test_record_loopback.py -v`
Expected: PASS (both loopback variants)

- [ ] **Step 5: Commit**

```bash
git add linecaller/live/rtp_sender.py linecaller/tools/make_fake60.py tests/test_make_fake60.py tests/test_record_loopback.py
git commit -m "feat(tools): 60 fps Pi-like H.264 from a take; shared RTP/SEI sender"
```

---

### Task 4: Fake Pis

**Files:**
- Create: `linecaller/tools/fake_pis.py`
- Test: `tests/test_fake_pis.py`

**Interfaces:**
- Consumes: `RtpH264Sender`, `sei_nal` (Task 3); `camera_status.parse_reply`, `CameraStreamReceiver` (existing).
- Produces:
  - `fake_rig(rig: dict) -> dict` — `cameras.json` content with each camera's `ips` replaced by `[f"127.0.0.{10 + id}"]`; everything else unchanged.
  - `class StartClock` — `t0() -> int`: the first call fixes `T0` = now rounded up to a 1/60 s slot plus 100 ms, and returns it; later calls return the same value.
  - `class FakePi(cam: dict, h264: Path, clock: StartClock, addr: str, control_port: int = 6000)`:
    - binds UDP `(addr, control_port)`; answers `discover` / `discover sync` with a status dict accepted by `parse_reply` (`type="status"`, `proto=2`, `host`, `camera_id`, `position`, `state` = `idle`/`streaming`, `sensor="ok"`, `clock_synced=True`);
    - on `play` from `(ip, _)`: if not already streaming, starts a thread that reads the `.h264` file's access units one at a time (PyAV demux, `format="h264"`) and sends unit k with `capture_ns = T0 + k * 10**9 // 60` at wall time `T0 + k/60`, to `(ip, cam["stream_port"])`; a second `play` while streaming is ignored;
    - on `stop`, or at end of file: stops sending; `close()` stops everything.
  - CLI: `python -m linecaller.tools.fake_pis <date>/<time> --half near|far` — writes `cameras.fake.json` (repo root) from `fake_rig`, starts one `FakePi` per half camera with a converted file, writes `<take>/fake60/run.json` = `{"t0_ns", "half", "cameras"}` once `T0` is fixed, prints progress, exits when all fakes finished or on Ctrl-C.

- [ ] **Step 1: Write the failing tests**

```python
def test_fake_rig_points_each_camera_at_its_loopback_address():
    rig = {"control_port": 6000, "cameras": [{"hostname": "pi-camera-0", "id": 0, "position": "BASELINE_NEAR", "stream_port": 5000, "ips": ["192.168.0.200"]}]}
    assert fake_rig(rig)["cameras"][0]["ips"] == ["127.0.0.10"]
    assert fake_rig(rig)["cameras"][0]["stream_port"] == 5000

def test_fake_pi_is_discovered(tmp_path):
    pi = FakePi(CAM0, tiny_h264, StartClock(), "127.0.0.10", control_port=free_port)
    found = camera_status.discover(timeout=0.5, port=free_port, unicast=["127.0.0.10"], broadcast=())
    assert found["pi-camera-0"][0] == "127.0.0.10"

def test_play_streams_every_frame_once_with_its_capture_time(tmp_path):
    # tiny 60-frame .h264 (make_fake60.convert of a 30-frame clip); CameraStreamReceiver on CAM0's stream port
    pi.handle(b"play", ("127.0.0.1", 0)); pi.handle(b"play", ("127.0.0.1", 0))   # second play ignored
    # wait ~1.5 s
    got = sorted capture_ns of received frames
    assert set(got) <= {t0 + k * SLOT for k in range(60)} and len(got) >= 50
    assert len(got) == len(set(got))                # nothing sent twice
```
(`handle(data, addr)` is the method the control loop calls; tests call it directly.)

- [ ] **Step 2: Run them to make sure they fail**

Run: `pytest tests/test_fake_pis.py -v`
Expected: FAIL (`ModuleNotFoundError`)

- [ ] **Step 3: Implement `fake_pis.py`**

- [ ] **Step 4: Run the tests**

Run: `pytest tests/test_fake_pis.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add linecaller/tools/fake_pis.py tests/test_fake_pis.py
git commit -m "feat(tools): fake Pis stream a converted take like the real ones"
```

---

### Task 5: The check

**Files:**
- Create: `linecaller/tools/check_fake_live.py`
- Modify: `docs/line-calling.md` (new section "Fake live test": the six steps of "How a run goes" from the spec, with commands)
- Test: `tests/test_check_fake_live.py`

**Interfaces:**
- Consumes: run folder from Task 2 (`run.json`, `frames.csv`, `detections.csv`, `calls.csv`); `<take>/fake60/run.json` (`t0_ns`) from Task 4; `LiveSession`, `call_lines._rows`, `compare_calls.compare` / `accepted`, `run_eval.score`, `eval_labels.load_labels`.
- Produces:
  - `take_offset(frames: pd.DataFrame, t0_ns: int) -> tuple[int, int]` — `(offset, spread)`: for rows with a capture time, `take_frame = round((capture_ns - t0_ns) * 60 / 1e9) // 2`, `offset = median(take_frame - frame)`, `spread = max |take_frame - frame - offset|`. Rows without capture time are ignored.
  - `reference_frames(dets: pd.DataFrame, frames: pd.DataFrame, offset: int, cams: list[int], blank: bool)` — iterator of `(f, {cam: [(cx, cy, conf)]})` over the run's live frames: trusted detections of take frame `f + offset`, only `cams`; with `blank=True`, `{}` where `searched == 0` and only the cameras listed in that row's `cams`.
  - `replay_calls(frames_iter, calib_dir: Path, cams: list[int], mode: str) -> pd.DataFrame` — `LiveSession(calib_dir, cams, frames_iter, mode=mode, fps=30.0)` stepped to the end, rows via `call_lines._rows`.
  - `check(take: str, run_dir: Path) -> dict` with keys `engine` (`{"pass": bool, "differ": int}`), `reference` (`compare` result + `"pass"` + `"offset_spread"`), `cost` (`{"searched_share", "missing_images", "lost": compare(full ref, blanked ref), "delay_median_s", "delay_p95_s", "score_live", "score_trusted"}`).
  - CLI: `python -m linecaller.tools.check_fake_live <date>/<time> <run_id>` prints the three parts; exit 0 only if engine and reference pass.
- Engine check: `replay_calls` on the run's own `detections.csv` (frames from `frames.csv`, so empty frames count) must equal `calls.csv` on `t, half, call, rejected` row for row.
- Reference pass: `compare_calls.accepted(compare(ref_blanked, live_calls, 30.0))` and `offset_spread == 0`.
- Scores: labels of the take (`session`, `take`) and half, calls' `t` shifted by `offset` into take frames, `run_eval.score(df, labels)`; `score_trusted` uses the full (unblanked) reference.
- Missing `calls.csv` → `FileNotFoundError` naming the path.

- [ ] **Step 1: Write the failing tests**

```python
def test_take_offset_ignores_frames_without_capture_time():
    t0 = 10**12
    fr = pd.DataFrame({"frame": [0, 1, 2], "capture_ns": [t0 + 6 * 10**9 // 60, None, t0 + 10 * 10**9 // 60], "searched": [1, 0, 1], "cams": ["0 1", "", "0 1"]})
    assert take_offset(fr, t0) == (3, 0)

def test_take_offset_reports_spread_when_frames_disagree():
    ...  # frame 2 maps one take frame later than the others
    assert take_offset(fr, t0)[1] == 1

def test_reference_blanks_skipped_frames_and_missing_cameras():
    # trusted dets on take frames 3..5 for cams 0,1,2; frames.csv: f0 searched cams "0 1", f1 skipped, f2 searched "0 1 2"
    out = dict(reference_frames(dets, fr, 3, [0, 1, 2], blank=True))
    assert set(out[0]) <= {0, 1} and out[1] == {} and set(out[2]) == {0, 1, 2}
    assert dict(reference_frames(dets, fr, 3, [0, 1, 2], blank=False))[1] != {}

def test_reference_covers_only_the_runs_frames():
    # run stopped early: frames.csv has 3 rows, trusted dets span 100 take frames
    assert len(list(reference_frames(dets, fr, 0, [0], blank=True))) == 3

def test_check_passes_on_a_run_that_matches_its_reference(tmp_path):
    # synthetic take from linecaller.testing (fast_rally_dets, make_cal) as analysis/detections.csv;
    # run folder made by RunLog from live frames = the same dets shifted by an offset, some frames skipped;
    # calls.csv from replay_calls on what RunLog saved
    r = check_dirs(take_dir, calib_dir, run_dir, labels=[])      # check() core with explicit paths
    assert r["engine"]["pass"] and r["reference"]["pass"]

def test_check_names_a_missing_calls_file(tmp_path):
    with pytest.raises(FileNotFoundError, match="calls.csv"):
        check_dirs(take_dir, calib_dir, run_dir_without_calls, labels=[])
```
`check(take, run_dir)` resolves the take, calibration and labels from the repo and calls `check_dirs(take_dir, calib_dir, run_dir, labels)`.

- [ ] **Step 2: Run them to make sure they fail**

Run: `pytest tests/test_check_fake_live.py -v`
Expected: FAIL (`ModuleNotFoundError`)

- [ ] **Step 3: Implement `check_fake_live.py`; write the `docs/line-calling.md` section**

- [ ] **Step 4: Run the tests and the whole suite**

Run: `pytest tests -q && (cd app/server && python -m pytest -q)`
Expected: all pass

- [ ] **Step 5: Commit**

```bash
git add linecaller/tools/check_fake_live.py tests/test_check_fake_live.py docs/line-calling.md
git commit -m "feat(tools): check a fake live run against the trusted calls with the same skips"
```

---

### Task 6: First real fake live run and results

**Files:**
- Modify: `docs/roadmap.md` (live calling row, Phase 0 row), `docs/speed-benchmark.md` (new section with the (c) figures)

- [ ] **Step 1: Convert the take**

Run: `python -m linecaller.tools.make_fake60 2026-09-15/11-05-57`
Expected: six `.h264` files in `recordings/2026-09-15/11-05-57/fake60/`, each about 2× the mp4's frame count.

- [ ] **Step 2: Run the near half**

With `main.py` not running: start `python -m linecaller.tools.fake_pis 2026-09-15/11-05-57 --half near`, then the app with `LINEAPP_RIG_FILE=cameras.fake.json`. In the Live calling tab pick Near, press Start, let the whole take play (about 12 min), press Stop.
Expected: calls appear during the run; no "Pi clock off" warning; the fakes print that all cameras finished.

- [ ] **Step 3: Check it**

Run: `python -m linecaller.tools.check_fake_live 2026-09-15/11-05-57 <run_id>`
Expected: engine PASS, reference PASS with offset spread 0. If reference fails, follow the spec's fallback (detect on the converted files) before changing code.

- [ ] **Step 4: Repeat for the far half, then for `2026-09-15/11-18-43` both halves**

- [ ] **Step 5: Record results and commit**

Write the (c) figures (searched share, calls lost, delay, label scores) into `docs/speed-benchmark.md` and the outcome into `docs/roadmap.md` (live calling row: fake live test result; Phase 0 row).
```bash
git add docs/roadmap.md docs/speed-benchmark.md
git commit -m "docs: fake live test results (Phase 0 number)"
```
