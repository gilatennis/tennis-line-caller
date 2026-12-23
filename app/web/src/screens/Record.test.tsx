import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import Record from './Record'
import * as api from '../api'
import { createPreviewStore } from '../previews'
import { IDLE_RUN, NOT_RECORDING } from '../setup'
import type { CameraTile, Recording, Streams } from '../types'

const cam = (id: number, position: string): CameraTile =>
  ({ id, position, half: 'near', has_video: false, fps: null, calibrated: false, rms_px: null, calib_day: '2026-12-23' })
const ON: Recording = { ...NOT_RECORDING, recording: true, take: '2026-12-23/15-00-00', mode: 'doubles', elapsed_s: 5, minutes_left: 90 }
const props = {
  view: 'idle' as 'idle' | 'live' | 'take' | 'record', recording: NOT_RECORDING, onRecording: vi.fn(), run: IDLE_RUN, running: false,
  streams: { 0: 'streaming', 1: 'streaming' } as Streams, clockOff: [] as number[], previews: createPreviewStore(),
  calibrated: 0, onFit: () => {}, onCloseTake: () => {},
}

beforeEach(() => {
  vi.restoreAllMocks()
  vi.spyOn(api, 'cameras').mockResolvedValue([cam(0, 'BASELINE_NEAR'), cam(1, 'NET_NEAR_LEFT')])
})

describe('Record', () => {
  it('records as singles or doubles, and stops', async () => {
    const start = vi.spyOn(api, 'startRecording').mockResolvedValue(ON)
    const stop = vi.spyOn(api, 'stopRecording').mockResolvedValue({ ...NOT_RECORDING, saved: ON.take })
    const onRecording = vi.fn()
    const { rerender } = render(<Record {...props} onRecording={onRecording} />)
    expect(screen.getByRole('group', { name: 'Match type' })).toHaveTextContent('can be changed later in Takes')
    await userEvent.click(screen.getByRole('radio', { name: 'Doubles' }))
    await userEvent.click(screen.getByRole('button', { name: 'Record' }))
    expect(start).toHaveBeenCalledWith('doubles')
    await waitFor(() => expect(onRecording).toHaveBeenCalledWith(ON))
    rerender(<Record {...props} view="record" recording={ON} onRecording={onRecording} />)
    expect(screen.getAllByText('Recording')).toHaveLength(2)
    expect(screen.getByRole('button', { name: '1. Calibrate cameras' })).toBeDisabled()
    await userEvent.click(screen.getByRole('button', { name: 'Stop recording' }))
    expect(stop).toHaveBeenCalled()
    rerender(<Record {...props} recording={{ ...NOT_RECORDING, saved: ON.take }} />)
    expect(screen.getByRole('status')).toHaveTextContent('Saved as the 15:00:00 take')
  })

  it('warns about missing cameras, clocks and disk space', async () => {
    const { rerender } = render(<Record {...props} streams={{ 0: 'streaming', 1: 'missing' }} clockOff={[0]} />)
    expect(await screen.findByText('Would not be recorded: Net, near left.')).toBeInTheDocument()
    expect(screen.getByText(/Clock off.*Near baseline/)).toBeInTheDocument()
    rerender(<Record {...props} view="record" recording={{ ...ON, minutes_left: 12.4 }} streams={{ 0: 'streaming', 1: 'missing' }} />)
    expect(screen.getByText('Not recording: Net, near left.')).toBeInTheDocument()
    expect(screen.getByText('Disk space for about 12 more minutes')).toBeInTheDocument()
  })

  it('needs a camera, shows why a start failed, and is off during live calling or an open take', async () => {
    vi.spyOn(api, 'startRecording').mockRejectedValue(new Error('The disk is too full to record.'))
    const { rerender } = render(<Record {...props} streams={{ 0: 'missing' }} />)
    expect(screen.getByRole('button', { name: 'Record' })).toBeDisabled()
    rerender(<Record {...props} />)
    await userEvent.click(screen.getByRole('button', { name: 'Record' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('The disk is too full to record.')
    rerender(<Record {...props} view="live" />)
    expect(screen.queryByRole('button', { name: 'Record' })).toBeNull()
    rerender(<Record {...props} view="take" />)
    expect(screen.getByRole('button', { name: 'Close the take' })).toBeInTheDocument()
  })
})
