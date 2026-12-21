import type { CameraTile } from './types'

/** Lines must sit within this many pixels of the court for the calls to be trusted. */
export const GOOD_PX = 1.5

/** Cameras with video in the take whose calibration is missing or worse than GOOD_PX. */
export function needsCalibrating(cams: CameraTile[]): CameraTile[] {
  return cams.filter((c) => c.has_video && (!c.calibrated || c.rms_px == null || c.rms_px > GOOD_PX))
}

export function accuracyLabel(rmsPx: number): string {
  return `Line accuracy: ${rmsPx <= GOOD_PX ? 'good' : 'redo'} (${rmsPx.toFixed(1)} px)`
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
  return { day: `${day} ${MONTHS[m - 1]} ${y}`, time: t.replaceAll('-', ':') }
}
