import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import Live from './Live'
import * as api from '../api'
import type { Call, RunState } from '../types'

const IDLE: RunState = {
  state: 'idle', run_id: null, take: null, mode: null, source: null,
  frame: 0, n_frames: 0, fps: null, error: null, status: null,
}
const RUN: RunState = { ...IDLE, state: 'running', run_id: 7, take: 't', frame: 120, n_frames: 600, fps: 60, status: 'running' }
const mk = (event: number, o: Partial<Call> = {}): Call => ({
  run_id: 7, event, rally: 1, t_s: 1.5 * event, half: 'near', call: 'OUT', signed_distance: 0.12,
  x: 1, z: 5, cams: [0, 1], flags: [], rejected: '', delay_s: 0.4, ...o,
})

const speak = vi.fn()
beforeEach(() => {
  vi.restoreAllMocks()
  speak.mockClear()
  Object.assign(window, { speechSynthesis: { speak } })
  Object.assign(window, { SpeechSynthesisUtterance: class { text: string; constructor(t: string) { this.text = t } } })
})
afterEach(() => { delete (window as unknown as Record<string, unknown>).speechSynthesis })

describe('Live', () => {
  it('call message adds a dot and a list row', () => {
    render(<Live run={RUN} calls={[mk(1), mk(2, { call: 'IN', x: -2, z: -3 })]} fresh={null} />)
    expect(screen.getAllByTestId('court-dot')).toHaveLength(2)
    const rows = screen.getAllByTestId('call-row')
    expect(rows).toHaveLength(2)
    expect(within(rows[0]).getByText('IN')).toBeInTheDocument() // newest first
    expect(screen.getAllByTestId('court-dot')[0]).toHaveAttribute('data-call', 'OUT')
  })

  it('ignores calls of other runs and null positions get no dot', () => {
    render(<Live run={RUN} calls={[mk(1, { run_id: 3 }), mk(2, { x: null, z: null })]} fresh={null} />)
    expect(screen.getAllByTestId('call-row')).toHaveLength(1)
    expect(screen.queryAllByTestId('court-dot')).toHaveLength(0)
  })

  it('rejected call hidden until toggled', async () => {
    render(<Live run={RUN} calls={[mk(1), mk(2, { rejected: 'low confidence' })]} fresh={null} />)
    expect(screen.getAllByTestId('call-row')).toHaveLength(1)
    await userEvent.click(screen.getByLabelText(/show rejected/i))
    expect(screen.getAllByTestId('call-row')).toHaveLength(2)
    expect(screen.getAllByTestId('court-dot')).toHaveLength(2)
  })

  it('out call is spoken, rejected is not', () => {
    const { rerender } = render(<Live run={RUN} calls={[]} fresh={null} />)
    const a = mk(1)
    rerender(<Live run={RUN} calls={[a]} fresh={a} />)
    expect(speak).toHaveBeenCalledTimes(1)
    expect((speak.mock.calls[0][0] as { text: string }).text).toBe('Out')
    const b = mk(2, { rejected: 'x' })
    rerender(<Live run={RUN} calls={[a, b]} fresh={b} />)
    expect(speak).toHaveBeenCalledTimes(1)
    const c = mk(3, { call: 'IN' })
    rerender(<Live run={RUN} calls={[a, b, c]} fresh={c} />)
    expect((speak.mock.calls[1][0] as { text: string }).text).toBe('In')
  })

  it('does not speak calls that are not fresh (refill)', () => {
    render(<Live run={RUN} calls={[mk(1)]} fresh={null} />)
    expect(speak).not.toHaveBeenCalled()
  })

  it('does not re-speak a fresh call that predates mount', () => {
    render(<Live run={RUN} calls={[mk(1)]} fresh={mk(1)} />)
    expect(speak).not.toHaveBeenCalled()
  })

  it('start error shows detail', async () => {
    vi.spyOn(api, 'startRun').mockRejectedValue(new api.ApiError(422, 't: no analysis/detections.csv'))
    render(<Live run={IDLE} calls={[]} fresh={null} />)
    await userEvent.click(screen.getByRole('button', { name: /start/i }))
    expect(await screen.findByText(/no analysis\/detections\.csv/)).toBeInTheDocument()
  })

  it('start sends chosen source', async () => {
    const s = vi.spyOn(api, 'startRun').mockResolvedValue({ run_id: 8 })
    render(<Live run={IDLE} calls={[]} fresh={null} />)
    await userEvent.selectOptions(screen.getByLabelText(/source/i), 'detect')
    await userEvent.click(screen.getByRole('button', { name: /start/i }))
    expect(s).toHaveBeenCalledWith('detect')
  })

  it('stop and progress', async () => {
    const s = vi.spyOn(api, 'stopRun').mockResolvedValue(RUN)
    render(<Live run={RUN} calls={[]} fresh={null} />)
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '120')
    expect(screen.getByText(/2\.0 \/ 10\.0 s/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /stop/i }))
    expect(s).toHaveBeenCalled()
  })

  it('clicking a call shows its still', async () => {
    render(<Live run={RUN} calls={[mk(4)]} fresh={null} />)
    await userEvent.click(screen.getByTestId('call-row'))
    expect(screen.getByAltText(/still/i)).toHaveAttribute('src', '/api/runs/7/calls/4/still')
  })
})
