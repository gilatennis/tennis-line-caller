// Mirrors app/server/lineapp (schemas.py, runs.py, routers/*) field for field.

export type RunStatus = 'running' | 'done' | 'stopped' | 'error'
export type RunPhase = 'idle' | 'running' | 'stopping' | 'error'
export type Mode = 'singles' | 'doubles'
export type Source = 'cache' | 'detect'

export interface RunState {
  state: RunPhase
  run_id: number | null
  take: string | null
  mode: string | null
  source: string | null
  frame: number
  n_frames: number
  fps: number | null
  error: string | null
  status: RunStatus | null
  /** Live calling only: the half, and the latest cameras / speed / delay. */
  half?: string | null
  live?: LiveSummary | null
}

export interface LiveSummary {
  frames: number
  cameras: number[]
  searched_fps: number
  lag_s: number | null
  clock_off: number[] // cameras whose Pi clock is off: their frames are left out
}

export interface Call {
  run_id: number
  event: number
  rally: number
  t_s: number
  half: string
  call: 'IN' | 'OUT'
  signed_distance: number | null
  x: number | null
  z: number | null
  cams: number[]
  flags: string[]
  rejected: string
  delay_s: number
}

export interface Take {
  id: string
  mode?: string // absent when take.json is invalid (then `error` is set)
  error?: string
  cameras: number[]
  has_detections: boolean
  duration_s: number | null
  /** 'preparing': its videos are being made (or it is being recorded); 'unfinished': that was cut off. */
  video?: 'ready' | 'preparing' | 'unfinished'
}

export interface CameraTile {
  id: number
  position: string
  half: string
  has_video: boolean
  fps: number | null
  calibrated: boolean
  rms_px: number | null
  /** The day of the calibration: the take's, or, without a take, the one live calling uses. */
  calib_day: string
}

/** The idle camera streams, by camera id. */
export type StreamState = 'streaming' | 'starting' | 'missing' | 'busy'
export type Streams = Record<number, StreamState>
export interface CameraState { id: number; state: StreamState; clock_off: boolean }

/** A take being recorded, or, when `recording` is false, how the last one ended. */
export interface Recording {
  recording: boolean
  take: string | null
  mode: string | null
  elapsed_s: number
  cameras: CameraState[]
  /** Until the disk is too full. */
  minutes_left: number
  /** The last take saved. */
  saved: string | null
  error: string | null
}

export interface Settings {
  take: string | null
  mode: string | null
  take_mode: string | null
}

export interface DiscoveredCamera {
  id: number
  position: string
  available: boolean
  ip: string | null
  state: string
}

export interface RunRow {
  id: number
  take: string
  started_at: string | null
  ended_at: string | null
  mode: string
  take_mode: string | null
  source: string
  status: RunStatus
  n_events: number
}

export interface RunDetail extends RunRow {
  calls: Call[]
}

export interface CurrentRun {
  state: RunState
  calls: Call[]
}

// WebSocket messages (server -> browser)
export type RunStateMsg = { type: 'run_state' } & RunState
export interface ProgressMsg { type: 'progress'; frame: number; n_frames: number; live?: LiveSummary | null }
export type CallMsg = { type: 'call' } & Call
/** Sent after any PUT /api/settings (from any tab); same body as GET /api/settings. */
export type SettingsMsg = { type: 'settings' } & Settings
/** Sent when recording starts and stops, and every second meanwhile. */
export type RecordingMsg = { type: 'recording' } & Recording
export type WsMessage = RecordingMsg | RunStateMsg | ProgressMsg | CallMsg | SettingsMsg

// Calibration view (CalibSession.view)
export interface CalibFit { rms_px: number; flags: string[]; k1: number; k2: number }
export interface CalibView {
  frame: number
  points: { name: string; u: number; v: number }[]
  lines: { line: string; u: number; v: number }[]
  cal: CalibFit | null
  has_overlay: boolean
  /** A picture of the camera was taken today, to click on. */
  has_still: boolean
  key_points: string[]
  key_pts_xz: Record<string, [number, number]>
  line_geom: Record<string, [[number, number], [number, number]]>
}
