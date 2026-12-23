import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import History from './History'
import * as api from '../api'
import type { Call, RunDetail, RunRow } from '../types'

const row = (id: number, o: Partial<RunRow> = {}): RunRow => ({
  id, take: '2026-09-01/10-00-00', started_at: `2026-12-0${id}T10:00:00`, ended_at: `2026-12-0${id}T10:01:00`,
  mode: 'singles', take_mode: 'singles', source: 'cache', status: 'done', n_events: 2, ...o,
})
const mk = (run_id: number, event: number, o: Partial<Call> = {}): Call => ({
  run_id, event, rally: 1, t_s: 1.5 * event, half: 'near', call: 'OUT', signed_distance: 0.1,
  x: 1, z: 5, cams: [0], flags: [], rejected: '', delay_s: 0.4, ...o,
})

beforeEach(() => { vi.restoreAllMocks() })

describe('History', () => {
  it('lists runs newest first', async () => {
    vi.spyOn(api, 'runs').mockResolvedValue([row(1), row(3), row(2)])
    render(<History refreshKey={null} />)
    const rows = await screen.findAllByTestId('run-row')
    expect(rows.map((r) => within(r).getByTestId('run-id').textContent)).toEqual(['3', '2', '1'])
  })

  it('shows start times in local time', async () => {
    const iso = '2026-12-01T10:00:00+00:00'
    vi.spyOn(api, 'runs').mockResolvedValue([row(1, { started_at: iso })])
    render(<History refreshKey={null} />)
    const r = await screen.findByTestId('run-row')
    expect(within(r).getByText(new Date(iso).toLocaleString())).toBeInTheDocument()
    expect(within(r).queryByText(/2026-12-01 10:00:00/)).toBeNull()
  })

  it('opening a run shows its calls', async () => {
    vi.spyOn(api, 'runs').mockResolvedValue([row(1)])
    const detail: RunDetail = { ...row(1), calls: [mk(1, 1), mk(1, 2, { rejected: 'low conf' })] }
    const spy = vi.spyOn(api, 'run').mockResolvedValue(detail)
    render(<History refreshKey={null} />)
    await userEvent.click(await screen.findByTestId('run-row'))
    expect(spy).toHaveBeenCalledWith(1)
    expect(await screen.findAllByTestId('call-row')).toHaveLength(1)
    await userEvent.click(screen.getByLabelText(/show rejected/i))
    expect(screen.getAllByTestId('call-row')).toHaveLength(2)
    await userEvent.click(screen.getAllByTestId('call-row')[0])
    expect(screen.getByAltText(/still of call/i)).toHaveAttribute('src', expect.stringContaining('/api/runs/1/calls/'))
  })

  it('shows no picture for a live run: its times do not match the take video', async () => {
    vi.spyOn(api, 'runs').mockResolvedValue([row(1, { source: 'live' })])
    vi.spyOn(api, 'run').mockResolvedValue({ ...row(1, { source: 'live' }), calls: [mk(1, 1)] })
    render(<History refreshKey={null} />)
    await userEvent.click(await screen.findByTestId('run-row'))
    await userEvent.click(await screen.findByTestId('call-row'))
    expect(screen.queryByAltText(/still of call/i)).toBeNull()
  })

  it('marks a run whose mode differs from the take', async () => {
    vi.spyOn(api, 'runs').mockResolvedValue([row(1), row(2, { mode: 'doubles' })])
    render(<History refreshKey={null} />)
    await screen.findAllByTestId('run-row')
    const marks = screen.getAllByTestId('mode-mismatch')
    expect(marks).toHaveLength(1)
    expect(marks[0]).toHaveTextContent('doubles, take says singles')
  })
})
