import { beforeEach, describe, expect, it, vi } from 'vitest'
import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import TopBar from './TopBar'
import * as api from '../api'
import { NOT_RECORDING } from '../setup'
import type { CameraTile, RunState } from '../types'

const idle: RunState = { state: 'idle', run_id: null, take: null, mode: null, source: null, frame: 0, n_frames: 0, fps: null, error: null, status: null }
const today = () => { const d = new Date(); return [d.getFullYear(), d.getMonth() + 1, d.getDate()].map((n) => String(n).padStart(2, '0')).join('-') }
const cam = (id: number, position: string, o: Partial<CameraTile> = {}): CameraTile => ({
  id, position, half: 'near', has_video: true, fps: 60, calibrated: true, rms_px: 0.9, calib_day: today(), ...o,
})

beforeEach(() => {
  vi.restoreAllMocks()
  vi.spyOn(api, 'cameras').mockResolvedValue([cam(0, 'BASELINE_NEAR'), cam(1, 'NET_NEAR_LEFT')])
})

const props = { tab: 'takes' as const, onTab: () => {}, run: idle, view: 'idle' as 'idle' | 'live' | 'take', take: null as string | null,
  recording: NOT_RECORDING, onCloseTake: () => {}, onCalibrate: () => {}, sound: 'speech' as const, onSound: () => {} }

describe('TopBar', () => {
  it('shows the Cameras, Live calling, Record and Takes tabs', async () => {
    render(<TopBar {...props} />)
    for (const name of ['Cameras', 'Live calling', 'Record', 'Takes']) expect(screen.getByRole('button', { name })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Takes' })).toHaveClass('active')
    await act(async () => {})
  })

  it('names the one camera that needs calibrating and links to Calibrate', async () => {
    vi.mocked(api.cameras).mockResolvedValue([cam(0, 'BASELINE_NEAR'), cam(1, 'NET_NEAR_LEFT', { rms_px: 2.33 })])
    const onCalibrate = vi.fn()
    render(<TopBar {...props} onCalibrate={onCalibrate} />)
    await userEvent.click(await screen.findByRole('button', { name: 'Net, near left needs calibrating' }))
    expect(onCalibrate).toHaveBeenCalled()
  })

  it('counts several cameras that need calibrating', async () => {
    vi.mocked(api.cameras).mockResolvedValue([cam(0, 'BASELINE_NEAR', { calibrated: false, rms_px: null }), cam(1, 'NET_NEAR_LEFT', { rms_px: 2 })])
    render(<TopBar {...props} />)
    expect(await screen.findByRole('button', { name: '2 cameras need calibrating' })).toBeInTheDocument()
  })

  it('shows no chip when every camera is good', async () => {
    render(<TopBar {...props} />)
    await act(async () => {})
    expect(screen.queryByText(/needs? calibrating/)).toBeNull()
  })

  it('checks again after a fit, not on every tab change', async () => {
    const { rerender } = render(<TopBar {...props} tab="live" />)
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

  it('names the open take, which can be closed, and asks for no calibrating', async () => {
    vi.mocked(api.cameras).mockResolvedValue([cam(0, 'BASELINE_NEAR', { calib_day: '2026-09-15' })])
    const onCloseTake = vi.fn()
    const take = { ...props, view: 'take' as const, take: '2026-09-15/11-05-57', onCloseTake }
    const { rerender } = render(<TopBar {...take} />)
    expect(screen.getByTestId('open-take')).toHaveTextContent('Viewing take 15 September 2026, 11:05:57')
    await userEvent.click(screen.getByRole('button', { name: 'Close' }))
    expect(onCloseTake).toHaveBeenCalled()
    expect(screen.queryByText(/needs? calibrating/)).toBeNull()
    rerender(<TopBar {...take} run={{ ...idle, state: 'running', source: 'cache' }} />)
    expect(screen.getByRole('button', { name: 'Close' })).toBeDisabled()
    rerender(<TopBar {...props} />)
    expect(await screen.findByText('Near baseline needs calibrating')).toBeInTheDocument() // an old day is not good
  })

  it('shows how long it has been recording, and asks for no calibrating', async () => {
    vi.mocked(api.cameras).mockResolvedValue([cam(0, 'BASELINE_NEAR', { calib_day: '2026-09-15' })])
    render(<TopBar {...props} view="record" recording={{ ...NOT_RECORDING, recording: true, elapsed_s: 3665.4 }} />)
    expect(screen.getByTestId('recording')).toHaveTextContent('Recording 1:01:05')
    await act(async () => {})
    expect(screen.queryByText(/needs? calibrating/)).toBeNull()
  })

  it('shows replay progress while running', async () => {
    render(<TopBar {...props} run={{ ...idle, state: 'running', status: 'running', frame: 30, n_frames: 600 }} />)
    expect(screen.getByTestId('run-state')).toHaveTextContent('Replaying 30/600')
    await act(async () => {})
  })
})
