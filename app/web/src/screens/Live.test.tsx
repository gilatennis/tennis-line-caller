import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import Live from './Live'
import { createPreviewStore } from '../components/CameraGrid'
import * as api from '../api'
import type { CameraTile, Call, RunState } from '../types'

const IDLE: RunState = {
  state: 'idle', run_id: null, take: null, mode: null, source: null,
  frame: 0, n_frames: 0, fps: null, error: null, status: null,
}
const RUN: RunState = { ...IDLE, state: 'running', run_id: 7, take: 't', frame: 120, n_frames: 600, fps: 60, status: 'running' }
const mk = (event: number, o: Partial<Call> = {}): Call => ({
  run_id: 7, event, rally: 1, t_s: 1.5 * event, half: 'near', call: 'OUT', signed_distance: 0.12,
  x: 1, z: 5, cams: [0, 1], flags: [], rejected: '', delay_s: 0.4, ...o,
})

const CAMS: CameraTile[] = [
  { id: 0, position: 'BASELINE_FAR', half: 'far', has_video: true, fps: 30, calibrated: true, rms_px: 0.4 },
  { id: 5, position: 'BASELINE_NEAR', half: 'near', has_video: true, fps: 30, calibrated: true, rms_px: 0.5 },
]
const G = { take: 't' as string | null, running: false, previews: createPreviewStore() }

const speak = vi.fn()
beforeEach(() => {
  vi.restoreAllMocks()
  vi.spyOn(api, 'cameras').mockResolvedValue(CAMS)
  speak.mockClear()
  Object.assign(window, { speechSynthesis: { speak } })
  Object.assign(window, { SpeechSynthesisUtterance: class { text: string; constructor(t: string) { this.text = t } } })
})
afterEach(() => { delete (window as unknown as Record<string, unknown>).speechSynthesis })

describe('Live', () => {
  it('call message adds a dot and a list row', () => {
    render(<Live {...G} run={RUN} calls={[mk(1), mk(2, { call: 'IN', x: -2, z: -3 })]} fresh={null} />)
    expect(screen.getAllByTestId('court-dot')).toHaveLength(2)
    const rows = screen.getAllByTestId('call-row')
    expect(rows).toHaveLength(2)
    expect(within(rows[0]).getByText('IN')).toBeInTheDocument() // newest first
    expect(screen.getAllByTestId('court-dot')[0]).toHaveAttribute('data-call', 'OUT')
  })

  it('ignores calls of other runs and null positions get no dot', () => {
    render(<Live {...G} run={RUN} calls={[mk(1, { run_id: 3 }), mk(2, { x: null, z: null })]} fresh={null} />)
    expect(screen.getAllByTestId('call-row')).toHaveLength(1)
    expect(screen.queryAllByTestId('court-dot')).toHaveLength(0)
  })

  it('rejected call hidden until toggled', async () => {
    render(<Live {...G} run={RUN} calls={[mk(1), mk(2, { rejected: 'low confidence' })]} fresh={null} />)
    expect(screen.getAllByTestId('call-row')).toHaveLength(1)
    await userEvent.click(screen.getByLabelText(/show rejected/i))
    expect(screen.getAllByTestId('call-row')).toHaveLength(2)
    expect(screen.getAllByTestId('court-dot')).toHaveLength(2)
  })

  it('flashes a fresh call but leaves speaking to App', () => {
    const { rerender } = render(<Live {...G} run={RUN} calls={[]} fresh={null} />)
    const a = mk(1)
    rerender(<Live {...G} run={RUN} calls={[a]} fresh={a} />)
    expect(screen.getByTestId('call-flash')).toHaveTextContent('OUT')
    expect(speak).not.toHaveBeenCalled() // App speaks it; speaking here too would double it
    const b = mk(2, { rejected: 'x' })
    rerender(<Live {...G} run={RUN} calls={[a, b]} fresh={b} />)
    expect(screen.queryByTestId('call-flash')).toBeNull()
  })

  it('does not re-flash a fresh call that predates mount', () => {
    render(<Live {...G} run={RUN} calls={[mk(1)]} fresh={mk(1)} />)
    expect(screen.queryByTestId('call-flash')).toBeNull()
  })

  it('start error shows detail', async () => {
    vi.spyOn(api, 'startRun').mockRejectedValue(new api.ApiError(422, 't: no analysis/detections.csv'))
    render(<Live {...G} run={IDLE} calls={[]} fresh={null} />)
    await userEvent.click(screen.getByRole('button', { name: /start/i }))
    expect(await screen.findByText(/no analysis\/detections\.csv/)).toBeInTheDocument()
  })

  it('start sends chosen source', async () => {
    const s = vi.spyOn(api, 'startRun').mockResolvedValue({ run_id: 8 })
    render(<Live {...G} run={IDLE} calls={[]} fresh={null} />)
    await userEvent.selectOptions(screen.getByLabelText(/source/i), 'detect')
    await userEvent.click(screen.getByRole('button', { name: /start/i }))
    expect(s).toHaveBeenCalledWith('detect')
  })

  it('stop and progress', async () => {
    const s = vi.spyOn(api, 'stopRun').mockResolvedValue(RUN)
    render(<Live {...G} run={RUN} calls={[]} fresh={null} />)
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '120')
    expect(screen.getByText(/2\.0 \/ 10\.0 s/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /stop/i }))
    expect(s).toHaveBeenCalled()
  })

  it('clicking a call shows its still', async () => {
    render(<Live {...G} run={RUN} calls={[mk(4)]} fresh={null} />)
    await userEvent.click(screen.getByTestId('call-row'))
    expect(screen.getByAltText(/still/i)).toHaveAttribute('src', '/api/runs/7/calls/4/still')
  })

  it('shows the camera tiles next to the court map', async () => {
    render(<Live {...G} run={IDLE} calls={[]} fresh={null} />)
    const tiles = await screen.findAllByTestId('cam-tile')
    expect(tiles).toHaveLength(6) // every court position gets a slot; missing cameras say "no camera"
    expect(screen.getByRole('img', { name: 'camera 0' })).toBeInTheDocument()
    expect(screen.getByRole('img', { name: 'camera 5' })).toBeInTheDocument()
    expect(screen.getByTestId('court-map')).toBeInTheDocument()
  })

  it('has a Find cameras button', async () => {
    render(<Live {...G} run={IDLE} calls={[]} fresh={null} />)
    await screen.findAllByTestId('cam-tile')
    expect(screen.getByRole('button', { name: /find cameras/i })).toBeInTheDocument()
  })

  it('asks to select a take when none is selected', () => {
    render(<Live {...G} take={null} run={IDLE} calls={[]} fresh={null} />)
    expect(screen.getByText('Select a take.')).toBeInTheDocument()
    expect(screen.getByTestId('court-map')).toBeInTheDocument()
  })

  it('reloads tiles when the take changes', async () => {
    const { rerender } = render(<Live {...G} run={IDLE} calls={[]} fresh={null} />)
    await screen.findAllByTestId('cam-tile')
    rerender(<Live {...G} take="u" run={IDLE} calls={[]} fresh={null} />)
    await vi.waitFor(() => expect(api.cameras).toHaveBeenCalledWith('u'))
  })

  it('does not flash, on return, a call that arrived while hidden', () => {
    const c1 = mk(1) // App passes the same object on every render until the next call arrives
    const { rerender } = render(<Live {...G} visible={false} run={RUN} calls={[]} fresh={null} />)
    rerender(<Live {...G} visible={false} run={RUN} calls={[c1]} fresh={c1} />)
    rerender(<Live {...G} visible run={RUN} calls={[c1]} fresh={c1} />)
    expect(screen.queryByTestId('call-flash')).toBeNull()
    rerender(<Live {...G} visible run={RUN} calls={[c1, mk(2)]} fresh={mk(2)} />)
    expect(screen.getByTestId('call-flash')).toBeInTheDocument()
  })
})
