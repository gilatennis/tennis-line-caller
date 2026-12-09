import type { CameraTile } from './types'

export interface Slot { row: number; col: number; colSpan: number; cam: CameraTile | null }

// Court layout by camera position (never by id): far baseline on top, near baseline at the bottom.
const LAYOUT: { position: string; row: number; col: number; colSpan: number }[] = [
  { position: 'BASELINE_FAR', row: 1, col: 1, colSpan: 2 },
  { position: 'NET_FAR_LEFT', row: 2, col: 1, colSpan: 1 },
  { position: 'NET_FAR_RIGHT', row: 2, col: 2, colSpan: 1 },
  { position: 'NET_NEAR_LEFT', row: 3, col: 1, colSpan: 1 },
  { position: 'NET_NEAR_RIGHT', row: 3, col: 2, colSpan: 1 },
  { position: 'BASELINE_NEAR', row: 4, col: 1, colSpan: 2 },
]

export function gridSlots(cams: CameraTile[]): Slot[] {
  return LAYOUT.map(({ position, row, col, colSpan }) => ({
    row, col, colSpan, cam: cams.find((c) => c.position === position) ?? null,
  }))
}
