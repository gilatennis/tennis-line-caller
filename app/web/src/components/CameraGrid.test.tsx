import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, within, act } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import CameraGrid from './CameraGrid'
import { createPreviewStore } from '../previews'
import * as api from '../api'
import { IDLE_RUN } from '../setup'
import type { CameraTile, RunState } from '../types'

const POS = ['BASELINE_FAR', 'NET_FAR_LEFT', 'NET_FAR_RIGHT', 'NET_NEAR_LEFT', 'NET_NEAR_RIGHT', 'BASELINE_NEAR']
const cams: CameraTile[] = POS.map((position, i) => ({
  id: i, position, half: i < 3 ? 'far' : 'near', has_video: i !== 2, fps: i !== 2 ? 60 : null,
  calibrated: i === 0, rms_px: i === 0 ? 0.42 : null, calib_day: '2026-12-01',
}))
const TAKE = '2026-12-01/10-00-00'

beforeEach(() => {
  vi.restoreAllMocks()
  vi.spyOn(api, 'cameras').mockResolvedValue(cams)
})

const props = { view: 'take' as const, take: TAKE, run: IDLE_RUN, running: false, streams: {}, previews: createPreviewStore() }
const idle = { ...props, view: 'idle' as const, take: null }

describe('CameraGrid', () => {
  it('renders six tiles in court layout', async () => {
    render(<CameraGrid {...props} />)
    const tiles = await screen.findAllByTestId('cam-tile')
    expect(tiles).toHaveLength(6)
    expect(tiles.map((t) => t.getAttribute('data-position'))).toEqual(POS)
    expect(within(tiles[0]).getByText('Far baseline')).toBeInTheDocument()
    expect(within(tiles[0]).getByText('60 fps')).toBeInTheDocument()
    expect(within(tiles[0]).getByText('Line accuracy: good (0.4 px)')).toBeInTheDocument()
    expect(within(tiles[1]).getByText('Net, far left')).toBeInTheDocument()
    expect(within(tiles[1]).getByText('Not calibrated')).toBeInTheDocument()
    expect(within(tiles[0]).getByRole('img')).toHaveAttribute('src', expect.stringContaining(`/api/cameras/0/frame?take=${encodeURIComponent(TAKE)}`))
    expect(api.cameras).toHaveBeenCalledWith(TAKE)
  })

  it('offline tile is grey', async () => {
    render(<CameraGrid {...props} />)
    const tiles = await screen.findAllByTestId('cam-tile')
    expect(tiles[2]).toHaveClass('offline')
    expect(within(tiles[2]).queryByRole('img')).toBeNull()
    expect(within(tiles[2]).getByText('No video in this take')).toBeInTheDocument()
    expect(tiles[0]).not.toHaveClass('offline')
  })

  it('find cameras shows availability', async () => {
    vi.spyOn(api, 'discover').mockResolvedValue([
      { id: 0, position: 'BASELINE_FAR', available: true, ip: '10.0.0.5', state: 'streaming' },
      { id: 2, position: 'NET_FAR_RIGHT', available: false, ip: null, state: 'offline' },
    ])
    render(<CameraGrid {...props} />)
    await screen.findAllByTestId('cam-tile')
    await userEvent.click(screen.getByRole('button', { name: /find cameras/i }))
    expect(await screen.findByText(/cam 0.*available.*10\.0\.0\.5/i)).toBeInTheDocument()
    expect(screen.getByText(/cam 2.*unavailable/i)).toBeInTheDocument()
  })

  it('click opens large view', async () => {
    render(<CameraGrid {...props} />)
    const tiles = await screen.findAllByTestId('cam-tile')
    await userEvent.click(tiles[0])
    const big = screen.getByTestId('cam-large')
    expect(within(big).getByRole('img')).toBeInTheDocument()
    await userEvent.click(big)
    expect(screen.queryByTestId('cam-large')).toBeNull()
  })

  it('shows live preview while running and revokes the previous URL', async () => {
    let n = 0
    const create = vi.fn(() => `blob:u${n++}`)
    const revoke = vi.fn()
    Object.assign(URL, { createObjectURL: create, revokeObjectURL: revoke })
    const store = createPreviewStore()
    render(<CameraGrid {...props} running previews={store} />)
    const tiles = await screen.findAllByTestId('cam-tile')
    act(() => store.publish(0, new Blob(['a'])))
    await waitFor(() => expect(within(tiles[0]).getByRole('img')).toHaveAttribute('src', 'blob:u0'))
    act(() => store.publish(0, new Blob(['b'])))
    await waitFor(() => expect(within(tiles[0]).getByRole('img')).toHaveAttribute('src', 'blob:u1'))
    expect(revoke).toHaveBeenCalledWith('blob:u0')
  })

  it('says which cameras are live, left out, or not in the run', async () => {
    const run: RunState = {
      ...IDLE_RUN, state: 'running', source: 'live', half: 'near',
      live: { frames: 1, cameras: [3, 5], searched_fps: 30, lag_s: 0.4, clock_off: [4] },
    }
    render(<CameraGrid {...idle} view="live" running run={run} />)
    const tiles = await screen.findAllByTestId('cam-tile')
    expect(within(tiles[0]).getByText('Not in this run')).toBeInTheDocument()
    expect(within(tiles[0]).getByText('Live calling is running on the near half only.')).toBeInTheDocument()
    expect(within(tiles[0]).queryByText('waiting for preview')).toBeNull()
    expect(within(tiles[3]).getByText('Live')).toBeInTheDocument()
    expect(within(tiles[4]).getByText('Clock off: left out')).toBeInTheDocument()
  })

  it('shows the calibration day during live calling, not a line accuracy', async () => {
    const run: RunState = { ...IDLE_RUN, state: 'running', source: 'live', half: 'far' }
    render(<CameraGrid {...idle} view="live" running run={run} />)
    const old = await screen.findByText('Calibrated 1 December 2026 (0.4 px)')
    expect(old).toHaveClass('redo')
    expect(screen.queryByText(/Line accuracy/)).toBeNull()
    expect(screen.queryByText('60 fps')).toBeNull()
  })

  it('labels the pictures as stills when nothing is running', async () => {
    render(<CameraGrid {...props} />)
    expect(await screen.findAllByText('Still from the take')).toHaveLength(5)
  })

  it('marks the full-width baseline tiles as wide', async () => {
    render(<CameraGrid {...props} />)
    const tiles = await screen.findAllByTestId('cam-tile')
    const wide = tiles.filter((t) => t.classList.contains('wide')).map((t) => t.getAttribute('data-position'))
    expect(wide).toEqual(['BASELINE_FAR', 'BASELINE_NEAR'])
  })

  it('shows the streams, not a take, while nothing is running', async () => {
    Object.assign(URL, { createObjectURL: () => 'blob:s', revokeObjectURL: vi.fn() })
    const store = createPreviewStore()
    render(<CameraGrid {...idle} previews={store} streams={{ 0: 'streaming', 1: 'missing', 2: 'busy' }} />)
    const tiles = await screen.findAllByTestId('cam-tile')
    expect(api.cameras).toHaveBeenCalledWith(undefined)
    act(() => store.publish(0, new Blob(['a'])))
    expect(within(tiles[0]).getByText('Streaming')).toBeInTheDocument()
    expect(await within(tiles[0]).findByRole('img')).toHaveAttribute('src', 'blob:s')
    expect(within(tiles[1]).getByText('Camera not detected')).toBeInTheDocument()
    expect(within(tiles[2]).getByText('In use by the recording program')).toBeInTheDocument()
    expect(within(tiles[3]).getByText('Connecting…')).toBeInTheDocument()
    expect(screen.queryByText('Still from the take')).toBeNull()
    expect(screen.getAllByRole('img')).toHaveLength(1)
  })

  it('drops the picture of a camera that goes away', async () => {
    Object.assign(URL, { createObjectURL: () => 'blob:s', revokeObjectURL: vi.fn() })
    const store = createPreviewStore()
    const { rerender } = render(<CameraGrid {...idle} previews={store} streams={{ 0: 'streaming' }} />)
    await screen.findAllByTestId('cam-tile')
    act(() => store.publish(0, new Blob(['a'])))
    rerender(<CameraGrid {...idle} previews={store} streams={{ 0: 'missing' }} />)
    expect(screen.queryByRole('img')).toBeNull()
    expect(screen.getByText('Camera not detected')).toBeInTheDocument()
  })

  it('reloads the tiles when the take changes', async () => {
    const { rerender } = render(<CameraGrid {...props} />)
    await screen.findAllByTestId('cam-tile')
    rerender(<CameraGrid {...props} take="u" />)
    await waitFor(() => expect(api.cameras).toHaveBeenCalledWith('u'))
  })

  it('shows the new accuracy after a fit, without changing take', async () => {
    const { rerender } = render(<CameraGrid {...props} />)
    await screen.findAllByText('Not calibrated')
    vi.mocked(api.cameras).mockResolvedValue(cams.map((c) => ({ ...c, calibrated: true, rms_px: 0.8 })))
    rerender(<CameraGrid {...props} calibrated={1} />)
    await waitFor(() => expect(screen.queryByText('Not calibrated')).toBeNull())
  })
})
