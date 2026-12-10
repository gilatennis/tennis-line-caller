# Operator app

Web app for the line-calling system, with three tabs: **Live** (camera tiles, court map,
calls, Start/Stop), **Calibrate** (click the court lines per camera) and **History** (past runs).
Today Live replays a recorded take with the calls shown and announced. Design:
`docs/superpowers/specs/2026-12-09-operator-app-design.md`.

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

`http://<tailscale-ip>:8100` (or the machine's LAN IP). Pick a take, choose Singles or
Doubles, open Live, press Start.

## Development

Vite dev server with hot reload on port 5173; it proxies `/api` and `/ws` to the app on 8100,
so start `python -m lineapp` too:

    cd app/web && npm run dev

## Tests

    cd app/server && python -m pytest -q
    cd app/web && npm test
