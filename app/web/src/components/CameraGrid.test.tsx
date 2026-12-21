import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, within, act } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import CameraGrid, { createPreviewStore } from './CameraGrid'
import * as api from '../api'
import type { CameraTile } from '../types'

const POS = ['BASELINE_FAR', 'NET_FAR_LEFT', 'NET_FAR_RIGHT', 'NET_NEAR_LEFT', 'NET_NEAR_RIGHT', 'BASELINE_NEAR']
const cams: CameraTile[] = POS.map((position, i) => ({
  id: i, position, half: i < 3 ? 'far' : 'near', has_video: i !== 2, fps: i !== 2 ? 60 : null,
  calibrated: i === 0, rms_px: i === 0 ? 0.42 : null,
}))
const TAKE = '2026-12-01/10-00-00'

beforeEach(() => {
  vi.restoreAllMocks()
  vi.spyOn(api, 'cameras').mockResolvedValue(cams)
})

const props = { take: TAKE, running: false, previews: createPreviewStore() }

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
    expect(within(tiles[2]).getByText(/offline/i)).toBeInTheDocument()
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
    render(<CameraGrid take={TAKE} running previews={store} />)
    const tiles = await screen.findAllByTestId('cam-tile')
    act(() => store.publish(0, new Blob(['a'])))
    await waitFor(() => expect(within(tiles[0]).getByRole('img')).toHaveAttribute('src', 'blob:u0'))
    act(() => store.publish(0, new Blob(['b'])))
    await waitFor(() => expect(within(tiles[0]).getByRole('img')).toHaveAttribute('src', 'blob:u1'))
    expect(revoke).toHaveBeenCalledWith('blob:u0')
  })

  it('marks the full-width baseline tiles as wide', async () => {
    render(<CameraGrid {...props} />)
    const tiles = await screen.findAllByTestId('cam-tile')
    const wide = tiles.filter((t) => t.classList.contains('wide')).map((t) => t.getAttribute('data-position'))
    expect(wide).toEqual(['BASELINE_FAR', 'BASELINE_NEAR'])
  })

  it('asks to choose a take when none is chosen', () => {
    render(<CameraGrid {...props} take={null} />)
    expect(screen.getByText('Choose a take on the Takes screen to see its cameras.')).toBeInTheDocument()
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
