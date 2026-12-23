import { describe, expect, it } from 'vitest'
import { accuracyLabel, IDLE_RUN, liveCalibration, liveRun, positionName, runForTake, viewMode } from './setup'
import type { CameraTile, RunState } from './types'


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
  const cam = (o: Partial<CameraTile> = {}) => ({ calibrated: true, rms_px: 0.8, calib_day: '2026-12-23', ...o }) as CameraTile
  const now = new Date(2026, 11, 23, 9)
  it('is good only when from today and accurate', () => {
    expect(liveCalibration(cam(), now)).toEqual({ label: 'Calibrated today (0.8 px)', good: true })
    expect(liveCalibration(cam({ calib_day: '2026-09-15' }), now)).toEqual({ label: 'Calibrated 15 September 2026 (0.8 px)', good: false })
    expect(liveCalibration(cam({ rms_px: 2.3 }), now)).toEqual({ label: 'Calibrated today (2.3 px, redo)', good: false })
    expect(liveCalibration(cam({ calibrated: false, rms_px: null }), now)).toEqual({ label: 'Not calibrated', good: false })
  })
})

describe('viewMode', () => {
  const run = (state: RunState['state'], source: string): RunState => ({ ...IDLE_RUN, state, source })
  it('follows the run first, then the open take', () => {
    expect(viewMode(IDLE_RUN, null)).toBe('idle')
    expect(viewMode(IDLE_RUN, 'T')).toBe('take')
    expect(viewMode(run('running', 'live'), 'T')).toBe('live')
    expect(viewMode(run('stopping', 'live'), null)).toBe('live')
    expect(viewMode(run('running', 'cache'), null)).toBe('take')
  })
  it('a finished or failed run leaves its view', () => {
    expect(viewMode(run('idle', 'live'), null)).toBe('idle')
    expect(viewMode(run('error', 'live'), null)).toBe('idle')
    expect(viewMode(run('idle', 'cache'), 'T')).toBe('take')
  })
})
