import { beforeEach, describe, expect, it, vi } from 'vitest'
import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import TopBar from './TopBar'
import * as api from '../api'
import type { CameraTile, RunState } from '../types'

const idle: RunState = { state: 'idle', run_id: null, take: null, mode: null, source: null, frame: 0, n_frames: 0, fps: null, error: null, status: null }
const cam = (id: number, position: string, o: Partial<CameraTile> = {}): CameraTile => ({
  id, position, half: 'near', has_video: true, fps: 60, calibrated: true, rms_px: 0.9, ...o,
})

beforeEach(() => {
  vi.restoreAllMocks()
  vi.spyOn(api, 'cameras').mockResolvedValue([cam(0, 'BASELINE_NEAR'), cam(1, 'NET_NEAR_LEFT')])
})

const props = { tab: 'takes' as const, onTab: () => {}, run: idle, take: 'T' as string | null }

describe('TopBar', () => {
  it('shows the Cameras, Live calling, Takes and Calibrate tabs', async () => {
    render(<TopBar {...props} />)
    for (const name of ['Cameras', 'Live calling', 'Takes', 'Calibrate']) expect(screen.getByRole('button', { name })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Takes' })).toHaveClass('active')
    await act(async () => {})
  })

  it('names the one camera that needs calibrating and links to Calibrate', async () => {
    vi.mocked(api.cameras).mockResolvedValue([cam(0, 'BASELINE_NEAR'), cam(1, 'NET_NEAR_LEFT', { rms_px: 2.33 })])
    const onTab = vi.fn()
    render(<TopBar {...props} onTab={onTab} />)
    await userEvent.click(await screen.findByRole('button', { name: 'Net, near left needs calibrating' }))
    expect(onTab).toHaveBeenCalledWith('calibrate')
  })

  it('counts several cameras that need calibrating', async () => {
    vi.mocked(api.cameras).mockResolvedValue([cam(0, 'BASELINE_NEAR', { calibrated: false, rms_px: null }), cam(1, 'NET_NEAR_LEFT', { rms_px: 2 })])
    render(<TopBar {...props} />)
    expect(await screen.findByRole('button', { name: '2 cameras need calibrating' })).toBeInTheDocument()
  })

  it('shows no chip when every camera is good or no take is chosen', async () => {
    const { rerender } = render(<TopBar {...props} />)
    await act(async () => {})
    expect(screen.queryByText(/needs? calibrating/)).toBeNull()
    rerender(<TopBar {...props} take={null} />)
    await act(async () => {})
    expect(screen.queryByText(/needs? calibrating/)).toBeNull()
  })

  it('checks again after a fit, not on every tab change', async () => {
    const { rerender } = render(<TopBar {...props} tab="calibrate" />)
    await act(async () => {})
    rerender(<TopBar {...props} tab="takes" />)
    await act(async () => {})
    expect(api.cameras).toHaveBeenCalledTimes(1)
    rerender(<TopBar {...props} tab="takes" calibrated={1} />)
    await act(async () => {})
    expect(api.cameras).toHaveBeenCalledTimes(2)
  })

  it('names the half during live calling instead of calling it a replay', async () => {
    render(<TopBar {...props} run={{ ...idle, state: 'running', status: 'running', source: 'live', half: 'near' }} />)
    expect(screen.getByTestId('run-state')).toHaveTextContent('Live: near half')
    await act(async () => {})
  })

  it('shows replay progress while running', async () => {
    render(<TopBar {...props} run={{ ...idle, state: 'running', status: 'running', frame: 30, n_frames: 600 }} />)
    expect(screen.getByTestId('run-state')).toHaveTextContent('Replaying 30/600')
    await act(async () => {})
  })
})
