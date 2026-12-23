import type { CameraTile, Recording, RunState } from './types'

export const IDLE_RUN: RunState = {
  state: 'idle', run_id: null, take: null, mode: null, source: null,
  frame: 0, n_frames: 0, fps: null, error: null, status: null,
}

export const NOT_RECORDING: Recording = {
  recording: false, take: null, mode: null, elapsed_s: 0, cameras: [], minutes_left: 0, saved: null, error: null,
}

/** 65 -> "1:05", 3665 -> "1:01:05" */
export function clockText(seconds: number): string {
  const s = Math.floor(seconds)
  const two = (n: number) => String(n).padStart(2, '0')
  const h = Math.floor(s / 3600)
  return h ? `${h}:${two(Math.floor(s / 60) % 60)}:${two(s % 60)}` : `${Math.floor(s / 60)}:${two(s % 60)}`
}

export type View = 'idle' | 'live' | 'take' | 'record'

/** What the app is doing, which decides what every screen shows: calling lines live, looking at a take (open, or
 * being replayed), recording a take, or none of these. */
export function viewMode(run: RunState, take: string | null, recording = false): View {
  if (recording) return 'record'
  if (run.state === 'running' || run.state === 'stopping') return run.source === 'live' ? 'live' : 'take'
  return take ? 'take' : 'idle'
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

export function isToday(day: string, now = new Date()): boolean {
  const pad = (n: number) => String(n).padStart(2, '0')
  return day === `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`
}

/** A camera's calibration for live calling: its day, because the pixel error only says how well the lines
 * were clicked then, not where the camera points now. Good only when it is from today and within GOOD_PX. */
export function liveCalibration(c: CameraTile, now = new Date()): { label: string; good: boolean } {
  const acc = camAccuracy(c)
  if (!c.calibrated || c.rms_px == null) return acc
  const today = isToday(c.calib_day, now)
  const day = today ? 'today' : dayName(c.calib_day)
  return { label: `Calibrated ${day} (${c.rms_px.toFixed(1)} px${acc.good ? '' : ', redo'})`, good: today && acc.good }
}

/** "NET_NEAR_LEFT" -> "Net, near left"; "BASELINE_FAR" -> "Far baseline". */
export function positionName(position: string): string {
  const p = position.toLowerCase().split('_')
  if (p[0] === 'baseline') return `${p[1][0].toUpperCase()}${p[1].slice(1)} baseline`
  if (p[0] === 'net') return `Net, ${p.slice(1).join(' ')}`
  return position
}

const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']

/** "2026-12-21" -> "21 December 2026" */
export function dayName(date: string): string {
  const [y, m, day] = date.split('-').map(Number)
  return `${day} ${MONTHS[m - 1]} ${y}`
}

/** "2026-12-21/17-00-00" -> { day: "21 December 2026", time: "17:00:00" } */
export function takeParts(id: string) {
  const [d, t] = id.split('/')
  return { day: dayName(d), time: t.split('-').join(':') }
}
