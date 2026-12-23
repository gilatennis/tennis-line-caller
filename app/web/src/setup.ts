import type { CameraTile, RunState } from './types'

export const IDLE_RUN: RunState = {
  state: 'idle', run_id: null, take: null, mode: null, source: null,
  frame: 0, n_frames: 0, fps: null, error: null, status: null,
}

/** The run as the chosen take's screen sees it: a finished replay of another take shows as idle. */
export function runForTake(run: RunState, take: string | null): RunState {
  return run.source !== 'live' && (run.take == null || run.take === take) ? run : IDLE_RUN
}

/** The run the Live calling tab shows: a live run, else idle. */
export function liveRun(run: RunState): RunState {
  return run.source === 'live' ? run : IDLE_RUN
}

/** Lines must sit within this many pixels of the court for the calls to be trusted. */
export const GOOD_PX = 1.5

export function accuracyLabel(rmsPx: number): string {
  return `Line accuracy: ${rmsPx <= GOOD_PX ? 'good' : 'redo'} (${rmsPx.toFixed(1)} px)`
}

/** A camera's calibration as shown to the operator: good only when calibrated within GOOD_PX. */
export function camAccuracy(c: CameraTile): { label: string; good: boolean } {
  if (!c.calibrated || c.rms_px == null) return { label: 'Not calibrated', good: false }
  return { label: accuracyLabel(c.rms_px), good: c.rms_px <= GOOD_PX }
}

/** Whether the take was recorded today (this computer's date). Its day is also its calibration's day. */
export function isFromToday(takeId: string, now = new Date()): boolean {
  const pad = (n: number) => String(n).padStart(2, '0')
  return takeId.split('/')[0] === `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`
}

/** A camera's calibration during live calling: its day, because the pixel error only says how well the lines
 * were clicked then, not where the camera points now. Good only when it is from today and within GOOD_PX. */
export function liveCalibration(c: CameraTile, takeId: string, now = new Date()): { label: string; good: boolean } {
  const acc = camAccuracy(c)
  if (!c.calibrated || c.rms_px == null) return acc
  const today = isFromToday(takeId, now)
  const day = today ? 'today' : takeParts(takeId).day
  return { label: `Calibrated ${day} (${c.rms_px.toFixed(1)} px${acc.good ? '' : ', redo'})`, good: today && acc.good }
}

/** Cameras with video in the take whose calibration is missing or worse than GOOD_PX. */
export function needsCalibrating(cams: CameraTile[]): CameraTile[] {
  return cams.filter((c) => c.has_video && !camAccuracy(c).good)
}

/** "NET_NEAR_LEFT" -> "Net, near left"; "BASELINE_FAR" -> "Far baseline". */
export function positionName(position: string): string {
  const p = position.toLowerCase().split('_')
  if (p[0] === 'baseline') return `${p[1][0].toUpperCase()}${p[1].slice(1)} baseline`
  if (p[0] === 'net') return `Net, ${p.slice(1).join(' ')}`
  return position
}

const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']

/** "2026-12-21/17-00-00" -> { day: "21 December 2026", time: "17:00:00" } */
export function takeParts(id: string) {
  const [d, t] = id.split('/')
  const [y, m, day] = d.split('-').map(Number)
  return { day: `${day} ${MONTHS[m - 1]} ${y}`, time: t.split('-').join(':') }
}
