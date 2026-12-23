import { beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import Calibrate from './Calibrate'
import * as api from '../api'
import { createPreviewStore } from '../previews'
import type { CalibView, CameraTile, Streams } from '../types'

const view = (over: Partial<CalibView> = {}): CalibView => ({
  frame: 5, points: [], lines: [], cal: null, has_overlay: false, has_still: true,
  key_points: ['P_A', 'P_B', 'P_C'],
  key_pts_xz: { P_A: [0, 0], P_B: [1, 0], P_C: [1, 1] },
  line_geom: { L_1: [[0, 0], [1, 0]] },
  ...over,
})

const POS = ['BASELINE_FAR', 'NET_FAR_LEFT']
const cams: CameraTile[] = POS.map((position, i) => ({
  id: i, position, half: 'far', has_video: true, fps: 60, calibrated: false, rms_px: null, calib_day: '2026-12-01',
}))

const props = { running: false, streams: { 0: 'streaming', 1: 'streaming' } as Streams, previews: createPreviewStore() }

beforeEach(() => {
  vi.restoreAllMocks()
  vi.spyOn(api, 'cameras').mockResolvedValue(cams)
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null)
  vi.spyOn(api, 'calibration').mockResolvedValue(view())
  // jsdom has no layout: image natural 2000 wide, displayed at 1000 (half size)
  Object.defineProperty(HTMLImageElement.prototype, 'naturalWidth', { configurable: true, get: () => 2000 })
  Object.defineProperty(HTMLImageElement.prototype, 'naturalHeight', { configurable: true, get: () => 1000 })
  Object.defineProperty(HTMLImageElement.prototype, 'width', { configurable: true, get: () => 1000 })
  HTMLImageElement.prototype.getBoundingClientRect = () =>
    ({ left: 0, top: 0, right: 1000, bottom: 500, width: 1000, height: 500, x: 0, y: 0, toJSON() {} }) as DOMRect
})

const selected = () => document.querySelector('.item.sel')?.textContent ?? ''

describe('Calibrate', () => {
  it('click sends natural-pixel coordinates', async () => {
    const click = vi.spyOn(api, 'calibClick').mockResolvedValue(view({ points: [{ name: 'P_A', u: 200, v: 100 }] }))
    render(<Calibrate {...props} />)
    const img = await screen.findByAltText('calibration frame')
    expect(img).toHaveAttribute('src', expect.stringContaining('/api/calibration/0/still?t=5'))
    await userEvent.click(await screen.findByText('P_A'))
    fireEvent.click(img, { clientX: 100, clientY: 50 })
    await waitFor(() => expect(click).toHaveBeenCalled())
    expect(click).toHaveBeenCalledWith(0, { kind: 'point', name: 'P_A', u: 200, v: 100, frame: 5 })
  })

  it('placing a point advances the selection', async () => {
    vi.spyOn(api, 'calibClick').mockResolvedValue(view({ points: [{ name: 'P_A', u: 200, v: 100 }] }))
    render(<Calibrate {...props} />)
    const img = await screen.findByAltText('calibration frame')
    await userEvent.click(await screen.findByText('P_A'))
    fireEvent.click(img, { clientX: 100, clientY: 50 })
    await waitFor(() => expect(selected()).toContain('P_B'))
  })

  it('skip moves on without posting', async () => {
    const click = vi.spyOn(api, 'calibClick')
    render(<Calibrate {...props} />)
    await userEvent.click(await screen.findByText('P_A'))
    await userEvent.click(screen.getByRole('button', { name: 'Skip' }))
    expect(selected()).toContain('P_B')
    expect(click).not.toHaveBeenCalled()
  })

  it('names cameras plainly with their calibration', async () => {
    vi.mocked(api.cameras).mockResolvedValue([{ ...cams[0], calibrated: true, rms_px: 2.33 }, cams[1]])
    render(<Calibrate {...props} />)
    expect(await screen.findByRole('option', { name: 'Cam 0, Far baseline: Calibrated 1 December 2026 (2.3 px, redo)' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'Cam 1, Net, far left: Not calibrated' })).toBeInTheDocument()
  })

  it('fit shows line accuracy and the overlay', async () => {
    vi.spyOn(api, 'calibFit').mockResolvedValue({ rms_px: 0.42, flags: ['low_pts'], k1: 0.1, k2: -0.2 })
    render(<Calibrate {...props} />)
    await userEvent.click(await screen.findByRole('button', { name: 'Fit' }))
    expect(await screen.findByText(/Line accuracy: good \(0\.4 px\)/)).toBeInTheDocument()
    expect(screen.getByText(/low_pts/)).toBeInTheDocument()
    expect(screen.getByAltText('fit overlay')).toHaveAttribute('src', expect.stringContaining('/api/calibration/0/overlay'))
  })

  it('shows the api error detail', async () => {
    vi.spyOn(api, 'calibFit').mockRejectedValue(new api.ApiError(422, 'need 4 points'))
    render(<Calibrate {...props} />)
    await userEvent.click(await screen.findByRole('button', { name: 'Fit' }))
    expect(await screen.findByText(/need 4 points/)).toBeInTheDocument()
  })

  it('a new picture asks first when there are clicks', async () => {
    vi.spyOn(api, 'calibration').mockResolvedValue(view({ points: [{ name: 'P_A', u: 1, v: 1 }] }))
    const still = vi.spyOn(api, 'calibStill').mockResolvedValue(view({ frame: 6 }))
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    const onFit = vi.fn()
    render(<Calibrate {...props} onFit={onFit} />)
    await screen.findByAltText('calibration frame')
    await userEvent.click(screen.getByRole('button', { name: 'Take new picture' }))
    expect(confirm).toHaveBeenCalled()
    expect(still).not.toHaveBeenCalled()
    confirm.mockReturnValue(true)
    await userEvent.click(screen.getByRole('button', { name: 'Take new picture' }))
    await waitFor(() => expect(still).toHaveBeenCalledWith(0))
    await waitFor(() => expect(onFit).toHaveBeenCalled()) // the old fit is gone: the other screens must show it
    await waitFor(() => expect(screen.getByAltText('calibration frame')).toHaveAttribute('src', expect.stringContaining('t=6')))
  })

  it('without a picture shows the camera, and takes one only while it streams', async () => {
    Object.assign(URL, { createObjectURL: () => 'blob:live', revokeObjectURL: vi.fn() })
    vi.spyOn(api, 'calibration').mockResolvedValue(view({ has_still: false }))
    vi.spyOn(api, 'calibStill').mockResolvedValue(view())
    const { rerender } = render(<Calibrate {...props} streams={{ 0: 'missing' }} />)
    expect(await screen.findByText('Camera not detected')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Take picture' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Fit' })).toBeDisabled()
    rerender(<Calibrate {...props} />)
    act(() => props.previews.publish(0, new Blob(['a'])))
    expect(await screen.findByAltText('live view')).toHaveAttribute('src', 'blob:live')
    await userEvent.click(screen.getByRole('button', { name: 'Take picture' }))
    expect(await screen.findByAltText('calibration frame')).toBeInTheDocument()
  })

  it('disabled while running', async () => {
    const click = vi.spyOn(api, 'calibClick')
    render(<Calibrate {...props} running />)
    const img = await screen.findByAltText('calibration frame')
    expect(screen.getByRole('button', { name: 'Fit' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Take new picture' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Undo' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Skip' })).toBeDisabled()
    await userEvent.click(screen.getByText('P_A'))
    fireEvent.click(img, { clientX: 100, clientY: 50 })
    expect(click).not.toHaveBeenCalled()
  })

  it('camera picker comes from api.cameras and shows positions', async () => {
    render(<Calibrate {...props} />)
    expect(await screen.findByRole('option', { name: /^Cam 0, Far baseline/ })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: /^Cam 1, Net, far left/ })).toBeInTheDocument()
    expect(screen.getAllByRole('option')).toHaveLength(2)
    expect(api.cameras).toHaveBeenCalledWith()
  })

  it('a slow load for the old camera does not overwrite the new one', async () => {
    let resolve0!: (v: CalibView) => void
    vi.spyOn(api, 'calibration').mockImplementation((cam) =>
      cam === 0 ? new Promise((r) => { resolve0 = r }) : Promise.resolve(view({ frame: 7 })))
    render(<Calibrate {...props} />)
    await waitFor(() => expect(api.calibration).toHaveBeenCalledWith(0))
    await userEvent.selectOptions(await screen.findByRole('combobox'), '1')
    const img = await screen.findByAltText('calibration frame')
    expect(img).toHaveAttribute('src', expect.stringContaining('/api/calibration/1/still'))
    resolve0(view({ frame: 5, points: [{ name: 'P_A', u: 1, v: 1 }] }))
    await new Promise((r) => setTimeout(r, 20))
    expect(screen.getByAltText('calibration frame')).toHaveAttribute('src', expect.stringContaining('t=7'))
  })

  it('shows where the chosen camera stands, and picks another from the map', async () => {
    vi.spyOn(api, 'cameras').mockResolvedValue([
      { id: 0, position: 'BASELINE_NEAR' }, { id: 1, position: 'NET_NEAR_LEFT' },
    ].map((c) => ({ ...c, half: 'near', has_video: false, fps: null, calibrated: false, rms_px: null, calib_day: '2026-12-23' })))
    const load = vi.spyOn(api, 'calibration').mockResolvedValue(view())
    const { rerender } = render(<Calibrate {...props} />)
    expect(await screen.findByText(/Cam 0 is behind the middle of the near baseline/)).toBeInTheDocument()
    const mark = (id: number) => screen.getAllByTestId('calib-cam').find((e) => e.dataset.cam === String(id))!
    expect(mark(0)).toHaveAttribute('aria-current')
    await userEvent.click(mark(1))
    expect(await screen.findByText(/Cam 1 is at the left net post, facing the near half/)).toBeInTheDocument()
    expect(mark(1)).toHaveAttribute('aria-current')
    expect(mark(0)).not.toHaveAttribute('aria-current')
    expect(load).toHaveBeenLastCalledWith(1)
    rerender(<Calibrate {...props} running />)
    await userEvent.click(mark(0))
    expect(mark(1)).toHaveAttribute('aria-current') // locked during a run
  })
})
