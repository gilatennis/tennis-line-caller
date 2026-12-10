# Merge the Cameras screen into Live — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One Live screen showing the camera tiles next to the court map and call list; the Cameras tab goes away.

**Architecture:** Move the camera grid (tiles, large view, preview store, Find cameras) out of `screens/Cameras.tsx` into a reusable `components/CameraGrid.tsx`. Live renders it in a left column; court map and call list stay on the right. TopBar loses the Cameras tab and the app opens on Live. Front end only — no server or API change.

**Tech Stack:** React 18 + TypeScript + Vite, Vitest + Testing Library.

**Spec:** `docs/superpowers/specs/2026-12-09-operator-app-design.md` §3 (screens 1 and 3), as changed by the user on 2026-12-10: "merge the cameras screen with the screen that shows the 2d court", layout chosen = side by side.

## Global Constraints

- Layout, top to bottom: controls row (Source, Start, Stop, show rejected), progress bar, then two columns: **left** the **Find cameras** button and the camera grid in today's arrangement (cam5 / cam3 cam4 / cam1 cam2 / cam0, from `layout.ts gridSlots`), **right** the court map, then the call list with the bounce picture under it.
- On a window narrower than both columns, the right column wraps under the grid (flex-wrap); nothing scrolls sideways.
- Tabs become **Calibrate · Live · History**; the app opens on **Live**.
- Tile behaviour unchanged: still frame of the selected take when idle, live previews while running, click opens the large view, offline tiles say "offline: no video".
- Speech, the IN/OUT flash and the one-voice-per-browser rule are unchanged.
- No server, API or database change.

## Review Focus

1. No take selected: Live still shows controls and the court map; the grid area says "Select a take." instead of being blank.
2. Switching takes while on Live reloads the tiles for the new take (the effect keyed on `take` must survive the move).
3. A run started from another browser tab: tiles on this tab switch to live previews (driven by `running` from App, not local state).
4. Large view open when a run starts or stops: it switches between still and live without closing.
5. Calibrate still loads its own camera list (it calls `api.cameras` itself and must not depend on the grid).

---

### Task 1: Extract `CameraGrid` (pure move)

**Files:**
- Create: `app/web/src/components/CameraGrid.tsx`
- Create: `app/web/src/components/CameraGrid.test.tsx` (the tests from `screens/Cameras.test.tsx`, retargeted)
- Modify: `app/web/src/screens/Cameras.tsx` (becomes a thin wrapper rendering `<CameraGrid>`)

**Interfaces:**
- Produces: `export default function CameraGrid(props: { take: string | null; running: boolean; previews: PreviewStore }): JSX.Element` and `export { type PreviewStore, createPreviewStore }` from `components/CameraGrid.tsx`. Find cameras button and its result list live inside `CameraGrid`.

- [ ] **Step 1:** Copy `screens/Cameras.test.tsx` to `components/CameraGrid.test.tsx`, importing `CameraGrid, { createPreviewStore } from './CameraGrid'`. Run `cd app/web && npx vitest run src/components/CameraGrid.test.tsx`. Expected: FAIL, module not found.
- [ ] **Step 2:** Move `PreviewStore`, `createPreviewStore`, `usePreviewUrl`, `Tile`, `Large` and the grid body into `CameraGrid.tsx`; root element `<div className="cam-panel">`. `screens/Cameras.tsx` renders `<section className="panel cameras"><CameraGrid …/></section>` and re-exports `createPreviewStore`.
- [ ] **Step 3:** Run `npx vitest run`. Expected: all pass (old and new copies of the tests).
- [ ] **Step 4:** Commit `refactor(web): camera grid as a reusable component`.

### Task 2: Camera grid on the Live screen

**Files:**
- Modify: `app/web/src/screens/Live.tsx`, `app/web/src/App.tsx`, `app/web/src/app.css`
- Test: `app/web/src/screens/Live.test.tsx`

**Interfaces:**
- Consumes: `CameraGrid` from Task 1.
- Produces: `Live` props become `{ run, calls, fresh, take: string | null, running: boolean, previews: PreviewStore }`.

- [ ] **Step 1: Failing tests** in `Live.test.tsx` (mock `api.cameras` with two cameras as `CameraGrid.test.tsx` does):
  - `shows the camera tiles next to the court map`: `getAllByTestId('cam-tile')` has length 2 **and** the court map (`getByTestId('court-map')` or its existing role) is present.
  - `has a Find cameras button`: `getByRole('button', { name: /find cameras/i })`.
  - `asks to select a take when none is selected`: `take={null}` → `getByText('Select a take.')` and the court map still renders.
  - `reloads tiles when the take changes`: rerender with a second take id → `api.cameras` called with it.
- [ ] **Step 2:** Run `npx vitest run src/screens/Live.test.tsx`. Expected: the 4 new tests fail.
- [ ] **Step 3:** In `Live.tsx` wrap the body in `<div className="live-main">` with `<div className="live-cams"><CameraGrid take running previews/></div>` first, then a `<div className="live-right">` holding `CourtMap` and `live-side`. The Find cameras button stays inside `CameraGrid`, at the top of the left column. App passes `take`, `running`, `previews` to `Live`.
- [ ] **Step 4:** CSS: `.live-main { display:flex; flex-wrap:wrap; gap:1rem; align-items:flex-start }`, `.live-cams { flex: 1 1 560px; min-width: 0 }`, `.live-right { flex: 1 1 520px; display:flex; gap:1rem; flex-wrap:wrap }`; drop `.cam-grid`'s `max-width: 900px` inside `.live-cams`.
- [ ] **Step 5:** Run `npx vitest run`. Expected: all pass.
- [ ] **Step 6:** Commit `feat(web): camera tiles on the Live screen`.

### Task 3: Remove the Cameras tab

**Files:**
- Modify: `app/web/src/components/TopBar.tsx`, `app/web/src/App.tsx`, `app/web/src/App.test.tsx`, `app/web/src/components/TopBar.test.tsx`
- Delete: `app/web/src/screens/Cameras.tsx`, `app/web/src/screens/Cameras.test.tsx`

- [ ] **Step 1: Failing tests:** in `TopBar.test.tsx`, `shows Calibrate, Live and History tabs only` (no button named `Cameras`). In `App.test.tsx`, `opens on the Live tab` (`Live` button has class `active`); rename `speaks a live call while the Cameras tab is showing` to `…while the History tab is showing` (click History first); in `switching tabs does not repeat a call` use History instead of Cameras.
- [ ] **Step 2:** Run `npx vitest run`. Expected: those tests fail.
- [ ] **Step 3:** `Tab = 'calibrate' | 'live' | 'history'`, TABS without Cameras; `useState<Tab>('live')`; App imports `createPreviewStore` from `components/CameraGrid`; delete the Cameras screen and its test.
- [ ] **Step 4:** Run `npx vitest run && npx tsc -b && npm run build`. Expected: all pass, build clean.
- [ ] **Step 5:** Commit `feat(web): drop the Cameras tab; app opens on Live`.

### Task 4: Docs and a real check

**Files:**
- Modify: `docs/superpowers/specs/2026-12-09-operator-app-design.md` (§3 top bar and screens 1/3: note the 2026-12-10 merge), `README.md` / `app/README.md` if they list the tabs.

- [ ] **Step 1:** Update the docs; run `scripts/check_docs.sh`. Expected: exit 0.
- [ ] **Step 2:** With the running app on port 8100 serving the new build, open it in a browser, select 2026-09-15/11-05-57, start a cached run: tiles show live previews beside the court map, calls appear and are spoken once. Screenshot for the user.
- [ ] **Step 3:** Commit `docs: Live screen now includes the camera tiles`.
