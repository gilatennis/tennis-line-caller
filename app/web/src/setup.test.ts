import { describe, expect, it } from 'vitest'
import { accuracyLabel, IDLE_RUN, liveCalibration, liveRun, needsCalibrating, positionName, runForTake } from './setup'
import type { CameraTile } from './types'

const cam = (id: number, over: Partial<CameraTile> = {}): CameraTile => ({
  id, position: 'NET_NEAR_LEFT', half: 'near', has_video: true, fps: 60, calibrated: true, rms_px: 0.9, ...over,
})

describe('runForTake', () => {
  const done = { ...IDLE_RUN, state: 'idle' as const, run_id: 7, take: 't', frame: 600, n_frames: 600 }
  it('keeps a run of the chosen take', () => expect(runForTake(done, 't')).toBe(done))
  it('shows a replay of another take as idle', () => expect(runForTake(done, 'other')).toEqual(IDLE_RUN))
  it('never shows live calling as a replay', () => expect(runForTake({ ...done, source: 'live' }, 't')).toEqual(IDLE_RUN))
})

describe('liveRun', () => {
  const r = { ...IDLE_RUN, state: 'running' as const, run_id: 8, take: 't' }
  it('keeps a live run', () => expect(liveRun({ ...r, source: 'live' })).toEqual({ ...r, source: 'live' }))
  it('shows a replay as idle', () => expect(liveRun({ ...r, source: 'cache' })).toEqual(IDLE_RUN))
})

describe('needsCalibrating', () => {
  it('flags cameras over 1.5 px or not calibrated', () => {
    const cams = [cam(0), cam(1, { rms_px: 2.33 }), cam(2, { calibrated: false, rms_px: null }), cam(3, { rms_px: 1.5 })]
    expect(needsCalibrating(cams).map((c) => c.id)).toEqual([1, 2])
  })
  it('ignores cameras with no video in the take', () => {
    expect(needsCalibrating([cam(4, { has_video: false, calibrated: false, rms_px: null })])).toEqual([])
  })
})

describe('accuracyLabel', () => {
  it('says good or redo with one decimal', () => {
    expect(accuracyLabel(0.94)).toBe('Line accuracy: good (0.9 px)')
    expect(accuracyLabel(2.33)).toBe('Line accuracy: redo (2.3 px)')
  })
})

describe('positionName', () => {
  it('turns rig positions into plain names', () => {
    expect(positionName('NET_NEAR_LEFT')).toBe('Net, near left')
    expect(positionName('BASELINE_FAR')).toBe('Far baseline')
  })
})

describe('liveCalibration', () => {
  const cam = { calibrated: true, rms_px: 0.8 } as CameraTile
  const now = new Date(2026, 11, 23, 9)
  it('is good only when from today and accurate', () => {
    expect(liveCalibration(cam, '2026-12-23/08-00-00', now)).toEqual({ label: 'Calibrated today (0.8 px)', good: true })
    expect(liveCalibration(cam, '2026-09-15/11-05-57', now)).toEqual({ label: 'Calibrated 15 September 2026 (0.8 px)', good: false })
    expect(liveCalibration({ ...cam, rms_px: 2.3 }, '2026-12-23/08-00-00', now)).toEqual({ label: 'Calibrated today (2.3 px, redo)', good: false })
    expect(liveCalibration({ ...cam, calibrated: false, rms_px: null }, '2026-12-23/08-00-00', now).label).toBe('Not calibrated')
  })
})
