import { describe, expect, it } from 'vitest'
import { gridSlots } from './layout'
import type { CameraTile } from './types'

const cam = (id: number, position: string): CameraTile => ({
  id, position, half: 'near', has_video: true, fps: 60, calibrated: true, rms_px: 1, calib_day: '2026-12-01',
})

describe('gridSlots', () => {
  it('places positions in four rows', () => {
    const cams = [
      cam(0, 'BASELINE_FAR'), cam(1, 'NET_NEAR_LEFT'), cam(2, 'NET_NEAR_RIGHT'),
      cam(3, 'NET_FAR_LEFT'), cam(4, 'NET_FAR_RIGHT'), cam(5, 'BASELINE_NEAR'),
    ]
    const slots = gridSlots(cams)
    expect(slots).toHaveLength(6)
    const at = (p: string) => slots.find((s) => s.cam?.position === p)!
    expect(at('BASELINE_FAR')).toMatchObject({ row: 1, col: 1, colSpan: 2 })
    expect(at('NET_FAR_LEFT')).toMatchObject({ row: 2, col: 1, colSpan: 1 })
    expect(at('NET_FAR_RIGHT')).toMatchObject({ row: 2, col: 2 })
    expect(at('NET_NEAR_LEFT')).toMatchObject({ row: 3, col: 1 })
    expect(at('NET_NEAR_RIGHT')).toMatchObject({ row: 3, col: 2 })
    expect(at('BASELINE_NEAR')).toMatchObject({ row: 4, col: 1, colSpan: 2 })
  })

  it('keeps empty slot for missing camera', () => {
    const slots = gridSlots([cam(0, 'BASELINE_FAR')])
    expect(slots).toHaveLength(6)
    expect(slots.filter((s) => s.cam === null)).toHaveLength(5)
    expect(slots[0].cam?.id).toBe(0)
  })
})
