# View modes (idle, live, take) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** the app shows what the system is doing now: camera streams when idle or live, take pictures only while a take is open.

**Architecture:** the server streams the detected cameras while a browser keeps asking (`CameraMonitor`), and hands them over to a run. Calibration belongs to a day and is made on a picture from the live camera. The web app derives one `viewMode` from the run and the open take.

**Tech Stack:** FastAPI, GStreamer receivers in `linecaller.live`, React, vitest, pytest.

**Spec:** the decisions agreed with the user on 2026-12-23, copied below.

## Global Constraints

- Idle: every camera that answers is streamed; others say "Camera not detected". The app opens idle, on Cameras.
- Live: the half being called is streamed; the other half says "Not in this run".
- Take: from opening a take until **Close**. Shows that take's pictures. Calibrate is not offered.
- Idle streams run only while a browser shows Cameras or Calibrate.
- `main.py` still records. While it holds the ports, tiles say "In use by the recording program".
- Live calling needs no take. It uses, per half, the newest day up to today that has a calibrated camera of that half; not today = the red warning. Singles/doubles is chosen in Live calling.
- Calibration is locked while a run is active. Old takes are calibrated from the command line.

## Review Focus

- Start pressed while idle streams are opening: the run must get the ports (Task 1).
- Browser closed without a goodbye: streams stop by themselves (Task 1).
- A camera unplugged and plugged in again while idle: its tile follows (Task 1).
- New picture after clicks: old clicks must not be fitted to the new picture (Task 2).
- Only some cameras calibrated today: never mix days within one half (Task 3).

### Task 1: idle streams

**Files:** create `app/server/lineapp/camera_monitor.py`, `app/server/tests/test_camera_monitor.py`; modify `main.py`, `runs.py`, `deps.py`, `routers/cameras.py`.

**Interfaces, produces:**
- `CameraMonitor(rig_file, publish, *, make_discovery, make_controller, make_receiver, busy, watch_s=15.0, rescan_s=5.0, silent_s=3.0)`
- `.watch() -> list[{"id": int, "state": "streaming"|"starting"|"missing"|"busy"}]`: keeps the streams wanted for `watch_s`
- `.latest(cam) -> image | None`, `.hold()` (returns once the ports are free), `.release()`, `.close()`
- `POST /api/cameras/watch` returns `.watch()`
- `RunManager(..., cameras=monitor)`: `hold()` before a run opens, `release()` when it ends or fails to start

- [ ] Tests: streams only while watched; hold stops and frees, release resumes; ports busy; a silent camera becomes missing and gets `play` again; a new camera is added; a run holds and releases, also on a failed start
- [ ] Implement, run, commit
- [ ] Measure six real streams: CPU, frames per camera

### Task 2: calibrate on a live picture

**Files:** modify `linecaller/core/calib_session.py`, `routers/calibration.py`; tests `tests/test_calib_session.py`, `app/server/tests/test_calibration_api.py`.

**Interfaces, produces:**
- `CalibSession.set_still(cam, img) -> view`: saves `still_cam<N>.png`, drops the clicks, new `frame` number; the view gains `has_still`
- `fit_camera` draws on the still when there is one; `set_frame` (command line) removes it
- `/api/calibration/{cam}...` lose `take` and use today's folder; `POST .../still` takes the monitor's latest picture (503 without one); `GET .../still` returns it; `/frame` is removed

- [ ] Tests, implement, run, commit

### Task 3: live calling without a take; closing a take

**Files:** modify `takes.py`, `runs.py`, `routers/runs.py`, `routers/settings.py`, `routers/cameras.py`, `main.py`; their tests.

**Interfaces, produces:**
- `takes.live_calib_day(paths, cams) -> str` (newest day up to today with a calibrated camera of `cams`, else today)
- `start_live(mode, half)`; the run's take is `"<day>/live"`; `POST /api/live {half, mode="singles"}`
- `PUT /api/settings {"take": null}` closes the take; server start closes it too
- `GET /api/cameras` without `take`: `has_video: false`, calibration of the half's live day; every row gains `calib_day`

- [ ] Tests, implement, run, commit

### Task 4: web view modes

**Files:** modify `setup.ts`, `types.ts`, `api.ts`, `App.tsx`, `CameraGrid.tsx`, `TopBar.tsx`, `Takes.tsx`, `Replay.tsx`; their tests.

**Interfaces, produces:** `viewMode(run, take) -> 'idle' | 'live' | 'take'`; `CameraGrid({ view, watching, take, run, running, previews, calibrated })`

- [ ] Tests, implement, run, commit

### Task 5: Calibrate inside Live calling

**Files:** modify `Calibrate.tsx`, `App.tsx`, `TopBar.tsx`; their tests.

- [ ] "Take new picture" (asks first when there are clicks), live view until there is one, no frame number, no tab; in take mode Live calling offers only Close
- [ ] Tests, implement, run, commit

### Task 6: READMEs and the real cameras

- [ ] Both READMEs and `docs/line-calling.md` section 8
- [ ] idle → calibrate → live → idle several times; a camera program stopped and started; ports held by another program
