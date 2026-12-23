# Operator app

Web app for the line-calling system, with four tabs:

- **Cameras:** find the Pis and see each camera's view, from the chosen take or the run in progress.
- **Live calling:** call one court half live from the cameras.
- **Takes:** choose or delete a recorded take, set singles or doubles, replay it with its calls, and see past runs.
- **Calibrate:** click the court lines per camera.

Calls are shown and announced in the browser. Design:
`docs/superpowers/specs/2026-12-09-operator-app-design.md` (older than the current tabs).

- `server/` — FastAPI (`lineapp`), SQLite for settings and runs
- `web/` — React + Vite single page; the built `web/dist` is served by FastAPI

## Install

    pip install -r app/server/requirements.txt     # in the processing environment
    cd app/web && npm ci

## Build and run

    cd app/web && npm run build
    cd app/server && python -m lineapp             # 0.0.0.0:8100

Options: `--host`, `--port`, `--db <file>`, `--speed <x>` (replay speed, default 1; `0` = as
fast as possible), `--debug` (logs the time each call is emitted).

The server has no authentication and listens on all interfaces (home network + Tailscale), so
only run it on trusted networks.

## Call sounds

The top bar switches between **Speech** (the browser's voice) and **Clips** (`/sounds/in.mp3`
and `/sounds/out.mp3`). Put your own clips in `app/web/public/sounds/` before `npm run build`;
the folder is git-ignored, and a missing clip falls back to speech. Only one tab per browser
announces calls.

## Open it from the MacBook

`http://<tailscale-ip>:8100` (or the machine's LAN IP). To replay a take: open Takes,
pick one, choose Singles or Doubles, and press a replay button.

## Live calling

Tested with fake Pis, not yet with the real ones (`docs/roadmap.md`).

1. Quit `linecaller.live.main`: only one program can receive the camera streams.
2. In Takes, choose a take from the same day. Live calling uses that day's court calibration
   (`calibration/<date>/`) and the chosen singles/doubles.
3. In Live calling, pick the near or far half and press **Start live calling**. The first start is
   slow: it loads the detector.
4. Press **Stop live calling** to end the run and stop the cameras.

- One half at a time, with at least 2 of its 3 cameras calibrated.
- The page names a camera whose Pi clock is more than 2 s off; its frames are left out.
- Each run is saved in `app/server/live-runs/<run_id>/` (git-ignored): `run.json`, `detections.csv`,
  `frames.csv`, `calls.csv`.
- `LINEAPP_RIG_FILE=<file>` uses another camera list than `cameras.json` (path from the repo root). The
  fake live test uses it: `docs/line-calling.md` section 7.

## Development

Vite dev server with hot reload on port 5173; it proxies `/api` and `/ws` to the app on 8100,
so start `python -m lineapp` too:

    cd app/web && npm run dev

## Tests

    cd app/server && python -m pytest -q
    cd app/web && npm test
