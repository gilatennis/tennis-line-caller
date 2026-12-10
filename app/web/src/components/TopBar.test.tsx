import { beforeEach, describe, expect, it, vi } from 'vitest'
import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import TopBar from './TopBar'
import * as api from '../api'
import type { RunState } from '../types'

const idle: RunState = { state: 'idle', run_id: null, take: null, mode: null, source: null, frame: 0, n_frames: 0, fps: null, error: null, status: null }

beforeEach(() => {
  vi.restoreAllMocks()
  vi.spyOn(api, 'takes').mockResolvedValue([
    { id: '2026-12-01/10-00-00', mode: 'doubles', cameras: [0, 1], has_detections: true, duration_s: 10 },
    { id: '2026-12-01/11-00-00', error: 'bad take.json', cameras: [], has_detections: false, duration_s: null },
  ])
  vi.spyOn(api, 'settings').mockResolvedValue({ take: '2026-12-01/10-00-00', mode: 'singles', take_mode: 'doubles' })
  vi.spyOn(api, 'putSettings').mockResolvedValue({ take: '2026-12-01/10-00-00', mode: 'doubles', take_mode: 'doubles' })
})

const props = { tab: 'live' as const, onTab: () => {}, run: idle }

describe('TopBar', () => {
  it('shows Calibrate, Live and History tabs only', async () => {
    render(<TopBar {...props} />)
    for (const name of ['Calibrate', 'Live', 'History']) expect(screen.getByRole('button', { name })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Cameras' })).toBeNull()
    await act(async () => {})
  })

  it("shows the take's own mode", async () => {
    render(<TopBar {...props} />)
    expect(await screen.findByText('take: doubles')).toBeInTheDocument()
    expect(screen.getByRole('option', { name: /bad take\.json/ })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Doubles' }))
    await waitFor(() => expect(api.putSettings).toHaveBeenCalledWith({ mode: 'doubles' }))
  })

  it('disables mode switch while running', async () => {
    render(<TopBar {...props} run={{ ...idle, state: 'running', status: 'running' }} />)
    await screen.findByText('take: doubles')
    expect(screen.getByRole('button', { name: 'Singles' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Doubles' })).toBeDisabled()
    expect(screen.getByText(/running/i)).toBeInTheDocument()
  })

  it('applies settings pushed from another tab and reloads the take list', async () => {
    const { rerender } = render(<TopBar {...props} />)
    await screen.findByText('take: doubles')
    expect(api.takes).toHaveBeenCalledTimes(1)
    const NEW = '2026-12-02/09-00-00'
    vi.mocked(api.takes).mockResolvedValue([
      { id: '2026-12-01/10-00-00', mode: 'doubles', cameras: [0, 1], has_detections: true, duration_s: 10 },
      { id: NEW, mode: 'singles', cameras: [0], has_detections: true, duration_s: 5 },
    ])
    rerender(<TopBar {...props} pushed={{ take: NEW, mode: 'singles', take_mode: 'singles' }} />)
    expect(await screen.findByText('take: singles')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByRole('combobox', { name: 'Take' })).toHaveValue(NEW))
    expect(screen.getByRole('button', { name: 'Singles' })).toHaveClass('active')
    expect(screen.getByRole('button', { name: 'Doubles' })).not.toHaveClass('active')
    expect(api.takes).toHaveBeenCalledTimes(2)
  })

  it('shows the running take and mode', async () => {
    render(<TopBar {...props} run={{ ...idle, state: 'running', status: 'running', take: '2026-11-30/08-00-00', mode: 'doubles' }} />)
    await screen.findByText('take: doubles')
    expect(screen.getByTestId('run-info')).toHaveTextContent('2026-11-30/08-00-00 · doubles')
  })

  it('switches the call sound between speech and clips', async () => {
    const onSound = vi.fn()
    render(<TopBar {...props} sound="speech" onSound={onSound} />)
    const sel = screen.getByRole('combobox', { name: 'Call sound' })
    expect(sel).toHaveValue('speech')
    await userEvent.selectOptions(sel, 'clips')
    expect(onSound).toHaveBeenCalledWith('clips')
  })
})
