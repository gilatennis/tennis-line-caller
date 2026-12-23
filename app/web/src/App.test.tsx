import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import App from './App'
import * as api from './api'
import type { Call, RunState, WsMessage } from './types'

type OnMessage = (m: WsMessage, replay?: boolean) => void
const ws = vi.hoisted(() => ({ onMessage: null as OnMessage | null }))
vi.mock('./ws', async (orig) => ({
  ...(await orig<typeof import('./ws')>()),
  connect: (onMessage: OnMessage) => { ws.onMessage = onMessage; return () => {} },
}))

const voice = vi.hoisted(() => ({ speaker: true, closed: 0 }))
vi.mock('./voice', () => ({
  createVoice: () => ({ isSpeaker: () => voice.speaker, close: () => { voice.closed += 1 } }),
}))

const TAKE = '2026-12-01/10-00-00'
const RUN: RunState = {
  state: 'running', run_id: 7, take: TAKE, mode: 'singles', source: 'cache',
  frame: 0, n_frames: 600, fps: 60, error: null, status: 'running',
}
const mk = (event: number, o: Partial<Call> = {}): Call => ({
  run_id: 7, event, rally: 1, t_s: 1.5 * event, half: 'near', call: 'OUT', signed_distance: 0.12,
  x: 1, z: 5, cams: [0, 1], flags: [], rejected: '', delay_s: 0.4, ...o,
})
const send = (m: WsMessage, replay?: boolean) => act(() => ws.onMessage!(m, replay))
const spoken = () => speak.mock.calls.map((c) => (c[0] as { text: string }).text)

const speak = vi.fn()
beforeEach(() => {
  vi.restoreAllMocks()
  speak.mockClear()
  ws.onMessage = null
  voice.speaker = true
  voice.closed = 0
  Object.assign(window, { speechSynthesis: { speak } })
  Object.assign(window, { SpeechSynthesisUtterance: class { text: string; constructor(t: string) { this.text = t } } })
  vi.spyOn(api, 'takes').mockResolvedValue([{ id: TAKE, mode: 'singles', cameras: [0, 1], has_detections: true, duration_s: 10 }])
  vi.spyOn(api, 'settings').mockResolvedValue({ take: TAKE, mode: 'singles', take_mode: 'singles' })
  vi.spyOn(api, 'cameras').mockResolvedValue([])
  vi.spyOn(api, 'runs').mockResolvedValue([])
  vi.spyOn(api, 'watchCameras').mockResolvedValue([])
})
afterEach(() => { delete (window as unknown as Record<string, unknown>).speechSynthesis })

describe('App speech', () => {
  it('opens on the Cameras tab', async () => {
    render(<App />)
    expect(screen.getByRole('button', { name: 'Cameras' })).toHaveClass('active')
    await act(async () => {})
  })

  it('speaks a replayed call while the Cameras tab is showing', async () => {
    render(<App />)
    await userEvent.click(screen.getByRole('button', { name: 'Cameras' }))
    expect(screen.getByRole('button', { name: 'Cameras' })).toHaveClass('active')
    send({ type: 'run_state', ...RUN })
    send({ type: 'call', ...mk(1) })
    expect(spoken()).toEqual(['Out'])
    send({ type: 'call', ...mk(2, { call: 'IN' }) })
    expect(spoken()).toEqual(['Out', 'In'])
    await act(async () => {})
  })

  it('does not speak replayed, rejected or other-run calls', async () => {
    render(<App />)
    send({ type: 'run_state', ...RUN })
    send({ type: 'call', ...mk(1) }, true)
    send({ type: 'call', ...mk(2, { rejected: 'low confidence' }) })
    send({ type: 'call', ...mk(3, { run_id: 6 }) })
    expect(speak).not.toHaveBeenCalled()
    await act(async () => {})
  })

  it('switching tabs does not repeat a call', async () => {
    render(<App />)
    send({ type: 'run_state', ...RUN })
    send({ type: 'call', ...mk(1) })
    await userEvent.click(screen.getByRole('button', { name: 'Cameras' }))
    await userEvent.click(screen.getByRole('button', { name: 'Takes' }))
    await userEvent.click(screen.getByRole('button', { name: 'Cameras' }))
    expect(spoken()).toEqual(['Out'])
  })

  it('a tab that does not hold the voice stays silent', async () => {
    voice.speaker = false
    render(<App />)
    send({ type: 'run_state', ...RUN })
    send({ type: 'call', ...mk(1) })
    expect(speak).not.toHaveBeenCalled()
    voice.speaker = true // this tab is shown again and takes the voice
    send({ type: 'call', ...mk(2, { call: 'IN' }) })
    expect(spoken()).toEqual(['In'])
    await act(async () => {})
  })

  it('gives up the voice when the app unmounts', async () => {
    const { unmount } = render(<App />)
    await act(async () => {})
    unmount()
    expect(voice.closed).toBe(1)
  })

  it('works without speechSynthesis', async () => {
    delete (window as unknown as Record<string, unknown>).speechSynthesis
    render(<App />)
    send({ type: 'run_state', ...RUN })
    expect(() => send({ type: 'call', ...mk(1) })).not.toThrow()
    await act(async () => {})
  })
})

describe('App settings', () => {
  it('a settings message from another tab updates the Takes screen', async () => {
    render(<App />)
    await userEvent.click(screen.getByRole('button', { name: 'Takes' }))
    const NEW = '2026-12-02/09-00-00'
    await screen.findAllByTestId('take-pick')
    vi.mocked(api.takes).mockResolvedValue([
      { id: TAKE, mode: 'singles', cameras: [0, 1], has_detections: true, duration_s: 10 },
      { id: NEW, mode: 'doubles', cameras: [0], has_detections: true, duration_s: 5 },
    ])
    send({ type: 'settings', take: NEW, mode: 'doubles', take_mode: 'doubles' })
    await waitFor(() => expect(screen.getAllByTestId('take-pick')).toHaveLength(2))
    expect(screen.getAllByTestId('take-pick')[1]).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: 'Doubles' })).toHaveClass('active')
    await waitFor(() => expect(api.cameras).toHaveBeenCalledWith(NEW)) // the screens follow the new take
  })

  it('choosing a take saves it as the setting', async () => {
    const NEW = '2026-12-02/09-00-00'
    vi.mocked(api.takes).mockResolvedValue([
      { id: TAKE, mode: 'singles', cameras: [0, 1], has_detections: true, duration_s: 10 },
      { id: NEW, mode: 'doubles', cameras: [0], has_detections: true, duration_s: 5 },
    ])
    const put = vi.spyOn(api, 'putSettings').mockResolvedValue({ take: NEW, mode: 'doubles', take_mode: 'doubles' })
    render(<App />)
    const picks = await screen.findAllByTestId('take-pick')
    await userEvent.click(picks[1])
    expect(put).toHaveBeenCalledWith({ take: NEW })
    await waitFor(() => expect(screen.getAllByTestId('take-pick')[1]).toHaveAttribute('aria-pressed', 'true'))
  })

  it('deleting a take removes it from the list', async () => {
    const del = vi.spyOn(api, 'deleteTake').mockResolvedValue({ deleted: TAKE })
    render(<App />)
    await userEvent.click(screen.getByRole('button', { name: 'Takes' }))
    await screen.findAllByTestId('take-pick')
    vi.mocked(api.takes).mockResolvedValue([])
    await userEvent.click(screen.getByRole('button', { name: 'Delete take' }))
    await userEvent.click(screen.getByRole('button', { name: 'Delete' }))
    expect(del).toHaveBeenCalledWith(TAKE)
    expect(await screen.findByText('No takes yet.')).toBeInTheDocument()
  })

  it('deleting the chosen take un-chooses it everywhere, without waiting for the server message', async () => {
    vi.spyOn(api, 'deleteTake').mockResolvedValue({ deleted: TAKE })
    render(<App />)
    await userEvent.click(screen.getByRole('button', { name: 'Takes' }))
    await screen.findAllByTestId('take-pick')
    await userEvent.click(screen.getByRole('button', { name: 'Delete take' }))
    await userEvent.click(screen.getByRole('button', { name: 'Delete' }))
    await userEvent.click(screen.getByRole('button', { name: 'Cameras' }))
    await waitFor(() => expect(api.watchCameras).toHaveBeenCalled()) // back to the cameras themselves
    expect(screen.queryByTestId('open-take')).toBeNull()
  })

  it('keeps the Cameras screen as it was across a tab switch', async () => {
    vi.spyOn(api, 'discover').mockResolvedValue([{ id: 0, position: 'BASELINE_NEAR', available: true, ip: '10.0.0.5', state: 'streaming' }])
    render(<App />)
    await userEvent.click(screen.getByRole('button', { name: 'Cameras' }))
    await userEvent.click(screen.getByRole('button', { name: /find cameras/i }))
    expect(await screen.findByText(/cam 0.*available/i)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Takes' }))
    await userEvent.click(screen.getByRole('button', { name: 'Cameras' }))
    expect(screen.getByText(/cam 0.*available/i)).toBeInTheDocument()
  })

  it('plays the clip instead of speaking when clips are chosen', async () => {
    const played: string[] = []
    Object.assign(window, { Audio: class { constructor(src: string) { played.push(src) } play() { return Promise.resolve() } } })
    render(<App />)
    await userEvent.selectOptions(await screen.findByRole('combobox', { name: 'Call sound' }), 'clips')
    send({ type: 'run_state', ...RUN })
    send({ type: 'call', ...mk(1) })
    expect(played).toEqual(['/sounds/out.mp3'])
    expect(speak).not.toHaveBeenCalled()
    expect(localStorage.getItem('lineapp.sound')).toBe('clips')
    localStorage.clear()
  })
})

describe('App views', () => {
  const NONE = { take: null, mode: 'singles', take_mode: null }

  it('asks for the camera streams only while they are shown and nothing else is going on', async () => {
    vi.mocked(api.settings).mockResolvedValue(NONE)
    render(<App />)
    await waitFor(() => expect(api.watchCameras).toHaveBeenCalledTimes(1))
    await userEvent.click(screen.getByRole('button', { name: 'Live calling' }))
    vi.mocked(api.watchCameras).mockClear()
    await userEvent.click(screen.getByRole('button', { name: 'Takes' }))
    expect(api.watchCameras).not.toHaveBeenCalled()
    send({ type: 'run_state', ...RUN, source: 'live', half: 'near' })
    await userEvent.click(screen.getByRole('button', { name: 'Cameras' }))
    expect(api.watchCameras).not.toHaveBeenCalled() // the run shows its own cameras
    send({ type: 'run_state', ...RUN, state: 'idle', source: 'live', half: 'near' })
    await waitFor(() => expect(api.watchCameras).toHaveBeenCalled())
  })

  it('an open take asks for no streams; closing it does', async () => {
    const put = vi.spyOn(api, 'putSettings').mockResolvedValue(NONE)
    render(<App />)
    await screen.findByTestId('open-take')
    expect(api.watchCameras).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: 'Live calling' }))
    expect(screen.queryByRole('button', { name: /calibrate/i })).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Close the take' }))
    expect(put).toHaveBeenCalledWith({ take: null })
    expect(await screen.findByRole('button', { name: '1. Calibrate cameras' })).toBeInTheDocument()
  })

  it('a recording started anywhere locks the other screens, and its take is listed after', async () => {
    vi.mocked(api.settings).mockResolvedValue(NONE)
    render(<App />)
    await waitFor(() => expect(api.watchCameras).toHaveBeenCalled())
    const rec = { recording: true, take: '2026-12-23/15-00-00', mode: 'singles', elapsed_s: 65, cameras: [], minutes_left: 90, saved: null, error: null }
    send({ type: 'recording', ...rec })
    expect(screen.getByTestId('recording')).toHaveTextContent('Recording 1:05')
    await userEvent.click(screen.getByRole('button', { name: 'Live calling' }))
    expect(screen.getByText('A take is being recorded. Stop it to call lines live.')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Takes' }))
    expect(screen.getByTestId('take-pick')).toBeDisabled()
    vi.mocked(api.takes).mockClear()
    send({ type: 'recording', ...rec, recording: false, take: null, saved: rec.take })
    await waitFor(() => expect(api.takes).toHaveBeenCalled())
    expect(screen.queryByTestId('recording')).toBeNull()
  })
})
