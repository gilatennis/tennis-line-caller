import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import Replay from './Replay'
import * as api from '../api'
import type { Call, CameraTile, RunState } from '../types'

const IDLE: RunState = {
  state: 'idle', run_id: null, take: null, mode: null, source: null,
  frame: 0, n_frames: 0, fps: null, error: null, status: null,
}
const RUN: RunState = { ...IDLE, state: 'running', run_id: 7, take: 't', frame: 120, n_frames: 600, fps: 60, status: 'running' }
const mk = (event: number, o: Partial<Call> = {}): Call => ({
  run_id: 7, event, rally: 1, t_s: 1.5 * event, half: 'near', call: 'OUT', signed_distance: 0.12,
  x: 1, z: 5, cams: [0, 1], flags: [], rejected: '', delay_s: 0.4, ...o,
})

const G = { hasDetections: true }

const speak = vi.fn()
beforeEach(() => {
  vi.restoreAllMocks()
  speak.mockClear()
  Object.assign(window, { speechSynthesis: { speak } })
  Object.assign(window, { SpeechSynthesisUtterance: class { text: string; constructor(t: string) { this.text = t } } })
})
afterEach(() => { delete (window as unknown as Record<string, unknown>).speechSynthesis })

describe('Replay', () => {
  it('call message adds a dot and a list row', () => {
    render(<Replay {...G} run={RUN} calls={[mk(1), mk(2, { call: 'IN', x: -2, z: -3 })]} fresh={null} />)
    expect(screen.getAllByTestId('court-dot')).toHaveLength(2)
    const rows = screen.getAllByTestId('call-row')
    expect(rows).toHaveLength(2)
    expect(within(rows[0]).getByText('IN')).toBeInTheDocument() // newest first
    expect(screen.getAllByTestId('court-dot')[0]).toHaveAttribute('data-call', 'OUT')
  })

  it('ignores calls of other runs and null positions get no dot', () => {
    render(<Replay {...G} run={RUN} calls={[mk(1, { run_id: 3 }), mk(2, { x: null, z: null })]} fresh={null} />)
    expect(screen.getAllByTestId('call-row')).toHaveLength(1)
    expect(screen.queryAllByTestId('court-dot')).toHaveLength(0)
  })

  it('rejected call hidden until toggled', async () => {
    render(<Replay {...G} run={RUN} calls={[mk(1), mk(2, { rejected: 'low confidence' })]} fresh={null} />)
    expect(screen.getAllByTestId('call-row')).toHaveLength(1)
    await userEvent.click(screen.getByLabelText(/show rejected/i))
    expect(screen.getAllByTestId('call-row')).toHaveLength(2)
    expect(screen.getAllByTestId('court-dot')).toHaveLength(2)
  })

  it('shows the last call in a panel, highlighted when it has just arrived, and leaves speaking to App', () => {
    const { rerender } = render(<Replay {...G} run={RUN} calls={[]} fresh={null} />)
    expect(screen.getByTestId('last-call')).toHaveTextContent('No calls yet')
    const a = mk(1)
    rerender(<Replay {...G} run={RUN} calls={[a]} fresh={a} />)
    expect(screen.getByTestId('last-call')).toHaveTextContent('OUT')
    expect(screen.getByTestId('last-call')).toHaveClass('new')
    expect(screen.queryByTestId('call-flash')).toBeNull() // nothing covers the court map any more
    expect(speak).not.toHaveBeenCalled() // App speaks it; speaking here too would double it
    const b = mk(2, { rejected: 'x', call: 'IN' })
    rerender(<Replay {...G} run={RUN} calls={[a, b]} fresh={b} />)
    expect(screen.getByTestId('last-call')).toHaveTextContent('OUT') // a rejected call is not a call
    expect(screen.getByTestId('last-call')).not.toHaveClass('new')
  })

  it('does not highlight a fresh call that predates mount', () => {
    render(<Replay {...G} run={RUN} calls={[mk(1)]} fresh={mk(1)} />)
    expect(screen.getByTestId('last-call')).toHaveTextContent('OUT')
    expect(screen.getByTestId('last-call')).not.toHaveClass('new')
  })

  it('start error shows detail', async () => {
    vi.spyOn(api, 'startRun').mockRejectedValue(new api.ApiError(422, 't: no analysis/detections.csv'))
    render(<Replay {...G} run={IDLE} calls={[]} fresh={null} />)
    await userEvent.click(screen.getByRole('button', { name: 'Replay with saved ball positions (fast)' }))
    expect(await screen.findByText(/no analysis\/detections\.csv/)).toBeInTheDocument()
  })

  it('each replay button sends its source', async () => {
    const s = vi.spyOn(api, 'startRun').mockResolvedValue({ run_id: 8 })
    render(<Replay {...G} run={IDLE} calls={[]} fresh={null} />)
    await userEvent.click(screen.getByRole('button', { name: 'Find the ball again (slower)' }))
    expect(s).toHaveBeenLastCalledWith('detect')
    await userEvent.click(screen.getByRole('button', { name: 'Replay with saved ball positions (fast)' }))
    expect(s).toHaveBeenLastCalledWith('cache')
  })

  it('the fast replay needs saved ball positions', () => {
    render(<Replay {...G} hasDetections={false} run={IDLE} calls={[]} fresh={null} />)
    expect(screen.getByRole('button', { name: 'Replay with saved ball positions (fast)' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Find the ball again (slower)' })).toBeEnabled()
  })

  it('replay buttons are off while a replay runs', () => {
    render(<Replay {...G} run={RUN} calls={[]} fresh={null} />)
    expect(screen.getByRole('button', { name: 'Find the ball again (slower)' })).toBeDisabled()
  })

  it('stop and progress', async () => {
    const s = vi.spyOn(api, 'stopRun').mockResolvedValue(RUN)
    render(<Replay {...G} run={RUN} calls={[]} fresh={null} />)
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '120')
    expect(screen.getByText(/2\.0 \/ 10\.0 s/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Stop replay' }))
    expect(s).toHaveBeenCalled()
  })

  it('clicking a call shows its still', async () => {
    render(<Replay {...G} run={RUN} calls={[mk(4)]} fresh={null} />)
    await userEvent.click(screen.getByTestId('call-row'))
    expect(screen.getByAltText(/still/i)).toHaveAttribute('src', '/api/runs/7/calls/4/still')
  })

  it('does not highlight, on return, a call that arrived while hidden', () => {
    const c1 = mk(1) // App passes the same object on every render until the next call arrives
    const { rerender } = render(<Replay {...G} visible={false} run={RUN} calls={[]} fresh={null} />)
    rerender(<Replay {...G} visible={false} run={RUN} calls={[c1]} fresh={c1} />)
    rerender(<Replay {...G} visible run={RUN} calls={[c1]} fresh={c1} />)
    expect(screen.getByTestId('last-call')).not.toHaveClass('new')
    rerender(<Replay {...G} visible run={RUN} calls={[c1, mk(2)]} fresh={mk(2)} />)
    expect(screen.getByTestId('last-call')).toHaveClass('new')
  })
})

describe('Replay in live mode', () => {
  const LIVE: RunState = {
    ...IDLE, state: 'running', run_id: 7, take: 't', source: 'live', half: 'far', fps: 30, status: 'running',
    live: { frames: 900, cameras: [3, 4, 5], searched_fps: 29.5, lag_s: 0.62, clock_off: [] },
  }

  it('starts live calling on the chosen half', async () => {
    const start = vi.spyOn(api, 'startLive').mockResolvedValue({ run_id: 8 })
    render(<Replay {...G} live run={IDLE} calls={[]} fresh={null} />)
    expect(screen.queryByText(/saved ball positions/)).toBeNull()
    await userEvent.click(screen.getByLabelText('Far half'))
    await userEvent.click(screen.getByRole('button', { name: 'Start live calling' }))
    expect(start).toHaveBeenCalledWith('far', 'singles')
  })

  it('warns when a camera\'s Pi clock is off', () => {
    const run = { ...LIVE, live: { ...LIVE.live!, clock_off: [4] } }
    render(<Replay {...G} live run={run} calls={[]} fresh={null} />)
    expect(screen.getByTestId('clock-off')).toHaveTextContent('Pi clock off on camera 4')
  })

  it('shows the cameras, speed and delay while live, and stops', async () => {
    const stop = vi.spyOn(api, 'stopRun').mockResolvedValue(IDLE)
    render(<Replay {...G} live run={LIVE} calls={[mk(1)]} fresh={null} />)
    expect(screen.getByTestId('live-status')).toHaveTextContent('Far half: 3 cameras, 29.5 fps, 0.6 s behind')
    expect(screen.getByRole('button', { name: 'Start live calling' })).toBeDisabled()
    await userEvent.click(screen.getByRole('button', { name: 'Stop live calling' }))
    expect(stop).toHaveBeenCalled()
  })

  it('shows why a start failed', async () => {
    vi.spyOn(api, 'startLive').mockRejectedValue(new Error('Camera ports [5000] are in use. Quit main.py first.'))
    render(<Replay {...G} live run={IDLE} calls={[]} fresh={null} />)
    await userEvent.click(screen.getByRole('button', { name: 'Start live calling' }))
    expect(await screen.findByText(/Quit main.py first/)).toBeInTheDocument()
  })

  it('says which calibration the chosen half uses', async () => {
    const d = new Date()
    const today = [d.getFullYear(), d.getMonth() + 1, d.getDate()].map((n) => String(n).padStart(2, '0')).join('-')
    const cam = (id: number, half: string, calib_day: string, calibrated = true): CameraTile =>
      ({ id, half, calib_day, calibrated, position: 'X', has_video: false, fps: null, rms_px: calibrated ? 1 : null })
    const cams = [cam(0, 'near', today), cam(1, 'near', today), cam(2, 'near', today, false), cam(3, 'far', '2026-01-02'), cam(4, 'far', '2026-01-02')]
    const { rerender } = render(<Replay {...G} live run={IDLE} calls={[]} fresh={null} cams={cams} />)
    expect(screen.getByTestId('live-calibration')).toHaveTextContent('Using today’s court calibration (2 of 3 cameras).')
    await userEvent.click(screen.getByRole('radio', { name: 'Far half' }))
    expect(screen.getByText(/calibration from 2 January 2026, not from today/)).toHaveClass('error')
    rerender(<Replay {...G} live run={IDLE} calls={[]} fresh={null} cams={cams.slice(0, 4)} />)
    expect(screen.getByText(/far half needs calibrating: 1 of 1 cameras done/)).toBeInTheDocument()
  })
})
