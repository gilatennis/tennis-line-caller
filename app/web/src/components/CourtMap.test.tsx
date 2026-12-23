import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import CourtMap, { CAMERA_SPOTS } from './CourtMap'
import * as api from '../api'
import type { CameraTile, Call } from '../types'

const call = (o: Partial<Call>): Call => ({
  run_id: 1, event: 1, rally: 1, t_s: 1, half: 'near', call: 'OUT', signed_distance: 0.1,
  x: 2, z: 5, cams: [0], flags: [], rejected: '', delay_s: 0.4, ...o,
})
const cam = (id: number, position: string): CameraTile => ({
  id, position, half: 'near', has_video: true, fps: 30, calibrated: true, rms_px: 1, calib_day: '2026-12-01',
})

beforeEach(() => { vi.restoreAllMocks() })

describe('CourtMap', () => {
  it('draws +x on the left, as seen from behind the near baseline', () => {
    vi.spyOn(api, 'cameras').mockResolvedValue([])
    render(<CourtMap calls={[call({ x: 2, z: 5 })]} showRejected={false} />)
    const dot = screen.getByTestId('court-dot')
    expect(Number(dot.getAttribute('cx'))).toBe(-2)
    expect(Number(dot.getAttribute('cy'))).toBe(5)
  })

  it('rings the newest call, and only that one', () => {
    vi.spyOn(api, 'cameras').mockResolvedValue([])
    const old = call({ event: 1, x: 1, z: 2 }), latest = call({ event: 2, x: 3, z: 4 })
    render(<CourtMap calls={[old, latest]} showRejected={false} latest={latest} />)
    const rings = screen.getAllByTestId('latest-ring')
    expect(rings).toHaveLength(1)
    expect(Number(rings[0].getAttribute('cx'))).toBe(-3)
    expect(Number(rings[0].getAttribute('cy'))).toBe(4)
  })

  it('fades the earlier bounces so the newest stands out, but keeps a chosen one bright', () => {
    vi.spyOn(api, 'cameras').mockResolvedValue([])
    const a = call({ event: 1 }), b = call({ event: 2 }), latest = call({ event: 3 })
    render(<CourtMap calls={[a, b, latest]} showRejected={false} latest={latest} selected={b} />)
    const op = screen.getAllByTestId('court-dot').map((d) => Number(d.getAttribute('opacity')))
    expect(op[0]).toBeLessThan(1) // an earlier bounce
    expect(op[1]).toBe(1) // the one picked in the list
    expect(op[2]).toBe(1) // the newest
  })

  it('draws every dot at full strength when no newest call is given (e.g. a finished run)', () => {
    vi.spyOn(api, 'cameras').mockResolvedValue([])
    render(<CourtMap calls={[call({ event: 1 }), call({ event: 2 })]} showRejected={false} />)
    expect(screen.getAllByTestId('court-dot').map((d) => d.getAttribute('opacity'))).toEqual(['1', '1'])
  })

  it('marks each camera at its rig position, labelled with its id', async () => {
    vi.spyOn(api, 'cameras').mockResolvedValue([cam(0, 'BASELINE_NEAR'), cam(1, 'NET_NEAR_LEFT'), cam(5, 'BASELINE_FAR')])
    render(<CourtMap calls={[]} showRejected={false} />)
    const marks = await screen.findAllByTestId('camera-mark')
    expect(marks.map((m) => m.getAttribute('data-cam'))).toEqual(['0', '1', '5'])
    expect(marks[1]).toHaveTextContent('cam 1')
    // near-left camera: near side of the net (z > 0), drawn on the left (negative svg x)
    const c1 = marks[1].querySelector('circle')!
    expect(Number(c1.getAttribute('cx'))).toBeLessThan(0)
    expect(Number(c1.getAttribute('cy'))).toBeGreaterThan(0)
  })

  it('skips cameras whose position it does not know, and survives a failed camera list', async () => {
    vi.spyOn(api, 'cameras').mockResolvedValue([cam(0, 'BASELINE_NEAR'), cam(9, 'ROOF')])
    const { unmount } = render(<CourtMap calls={[]} showRejected={false} />)
    expect(await screen.findAllByTestId('camera-mark')).toHaveLength(1)
    unmount()
    vi.spyOn(api, 'cameras').mockRejectedValue(new Error('down'))
    render(<CourtMap calls={[call({})]} showRejected={false} />)
    expect(screen.getByTestId('court-dot')).toBeInTheDocument()
    expect(screen.queryAllByTestId('camera-mark')).toHaveLength(0)
  })

  it('knows all six rig positions', () => {
    expect(Object.keys(CAMERA_SPOTS).sort()).toEqual(
      ['BASELINE_FAR', 'BASELINE_NEAR', 'NET_FAR_LEFT', 'NET_FAR_RIGHT', 'NET_NEAR_LEFT', 'NET_NEAR_RIGHT'])
  })

  it('keeps every camera label inside the map', async () => {
    vi.spyOn(api, 'cameras').mockResolvedValue(Object.keys(CAMERA_SPOTS).map((p, i) => cam(i, p)))
    render(<CourtMap calls={[]} showRejected={false} />)
    const marks = await screen.findAllByTestId('camera-mark')
    expect(marks).toHaveLength(6)
    const [, top, , h] = screen.getByTestId('court-map').getAttribute('viewBox')!.split(' ').map(Number)
    for (const m of marks) {
      const t = m.querySelector('text')!
      const y = Number(t.getAttribute('y')), size = Number(t.getAttribute('font-size'))
      expect(y - size).toBeGreaterThanOrEqual(top) // cap height stays below the top edge
      expect(y + 0.25 * size).toBeLessThanOrEqual(top + h) // descenders stay above the bottom edge
    }
  })
})
