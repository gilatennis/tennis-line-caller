import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import Calibrate from './Calibrate'
import * as api from '../api'
import type { CalibView, CameraTile } from '../types'

const TAKE = '2026-12-01/10-00-00'
const view = (over: Partial<CalibView> = {}): CalibView => ({
  frame: 5, points: [], lines: [], cal: null, has_overlay: false,
  key_points: ['P_A', 'P_B', 'P_C'],
  key_pts_xz: { P_A: [0, 0], P_B: [1, 0], P_C: [1, 1] },
  line_geom: { L_1: [[0, 0], [1, 0]] },
  ...over,
})

const POS = ['BASELINE_FAR', 'NET_FAR_LEFT']
const cams: CameraTile[] = POS.map((position, i) => ({
  id: i, position, half: 'far', has_video: true, fps: 60, calibrated: false, rms_px: null,
}))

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
    render(<Calibrate take={TAKE} running={false} />)
    const img = await screen.findByAltText('calibration frame')
    expect(img).toHaveAttribute('src', expect.stringContaining(`/api/cameras/0/frame?take=${encodeURIComponent(TAKE)}&n=5`))
    await userEvent.click(await screen.findByText('P_A'))
    fireEvent.click(img, { clientX: 100, clientY: 50 })
    await waitFor(() => expect(click).toHaveBeenCalled())
    expect(click).toHaveBeenCalledWith(0, { kind: 'point', name: 'P_A', u: 200, v: 100, frame: 5 }, TAKE)
  })

  it('placing a point advances the selection', async () => {
    vi.spyOn(api, 'calibClick').mockResolvedValue(view({ points: [{ name: 'P_A', u: 200, v: 100 }] }))
    render(<Calibrate take={TAKE} running={false} />)
    const img = await screen.findByAltText('calibration frame')
    await userEvent.click(await screen.findByText('P_A'))
    fireEvent.click(img, { clientX: 100, clientY: 50 })
    await waitFor(() => expect(selected()).toContain('P_B'))
  })

  it('skip moves on without posting', async () => {
    const click = vi.spyOn(api, 'calibClick')
    render(<Calibrate take={TAKE} running={false} />)
    await userEvent.click(await screen.findByText('P_A'))
    await userEvent.click(screen.getByRole('button', { name: 'Skip' }))
    expect(selected()).toContain('P_B')
    expect(click).not.toHaveBeenCalled()
  })

  it('names cameras plainly with their line accuracy', async () => {
    vi.mocked(api.cameras).mockResolvedValue([{ ...cams[0], calibrated: true, rms_px: 2.33 }, cams[1]])
    render(<Calibrate take={TAKE} running={false} />)
    expect(await screen.findByRole('option', { name: 'Far baseline, line accuracy: redo (2.3 px)' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'Net, far left, not calibrated' })).toBeInTheDocument()
  })

  it('fit shows line accuracy and the overlay', async () => {
    vi.spyOn(api, 'calibFit').mockResolvedValue({ rms_px: 0.42, flags: ['low_pts'], k1: 0.1, k2: -0.2 })
    render(<Calibrate take={TAKE} running={false} />)
    await userEvent.click(await screen.findByRole('button', { name: 'Fit' }))
    expect(await screen.findByText(/Line accuracy: good \(0\.4 px\)/)).toBeInTheDocument()
    expect(screen.getByText(/low_pts/)).toBeInTheDocument()
    expect(screen.getByAltText('fit overlay')).toHaveAttribute('src', expect.stringContaining('/api/calibration/0/overlay'))
  })

  it('shows the api error detail', async () => {
    vi.spyOn(api, 'calibFit').mockRejectedValue(new api.ApiError(422, 'need 4 points'))
    render(<Calibrate take={TAKE} running={false} />)
    await userEvent.click(await screen.findByRole('button', { name: 'Fit' }))
    expect(await screen.findByText(/need 4 points/)).toBeInTheDocument()
  })

  it('changing frame with clicks asks for confirmation', async () => {
    vi.spyOn(api, 'calibration').mockResolvedValue(view({ points: [{ name: 'P_A', u: 1, v: 1 }] }))
    const setFrame = vi.spyOn(api, 'calibSetFrame').mockResolvedValue(view({ frame: 9 }))
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    render(<Calibrate take={TAKE} running={false} />)
    const box = await screen.findByLabelText('Frame')
    await userEvent.clear(box)
    await userEvent.type(box, '9')
    await userEvent.click(screen.getByRole('button', { name: 'Load' }))
    expect(confirm).toHaveBeenCalled()
    expect(setFrame).not.toHaveBeenCalled()
    confirm.mockReturnValue(true)
    await userEvent.click(screen.getByRole('button', { name: 'Load' }))
    await waitFor(() => expect(setFrame).toHaveBeenCalledWith(0, 9, TAKE))
  })

  it('disabled while running', async () => {
    const click = vi.spyOn(api, 'calibClick')
    render(<Calibrate take={TAKE} running={true} />)
    const img = await screen.findByAltText('calibration frame')
    expect(screen.getByRole('button', { name: 'Fit' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Load' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Undo' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Skip' })).toBeDisabled()
    await userEvent.click(screen.getByText('P_A'))
    fireEvent.click(img, { clientX: 100, clientY: 50 })
    expect(click).not.toHaveBeenCalled()
  })

  it('camera picker comes from api.cameras and shows positions', async () => {
    render(<Calibrate take={TAKE} running={false} />)
    expect(await screen.findByRole('option', { name: /^Far baseline/ })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: /^Net, far left/ })).toBeInTheDocument()
    expect(screen.getAllByRole('option')).toHaveLength(2)
    expect(api.cameras).toHaveBeenCalledWith(TAKE)
  })

  it('a slow load for the old camera does not overwrite the new one', async () => {
    let resolve0!: (v: CalibView) => void
    vi.spyOn(api, 'calibration').mockImplementation((cam) =>
      cam === 0 ? new Promise((r) => { resolve0 = r }) : Promise.resolve(view({ frame: 7 })))
    render(<Calibrate take={TAKE} running={false} />)
    await waitFor(() => expect(api.calibration).toHaveBeenCalledWith(0, TAKE))
    await userEvent.selectOptions(await screen.findByRole('combobox'), '1')
    const img = await screen.findByAltText('calibration frame')
    expect(img).toHaveAttribute('src', expect.stringContaining('/api/cameras/1/frame'))
    resolve0(view({ frame: 5, points: [{ name: 'P_A', u: 1, v: 1 }] }))
    await new Promise((r) => setTimeout(r, 20))
    expect(screen.getByAltText('calibration frame')).toHaveAttribute('src', expect.stringContaining('n=7'))
    expect(screen.getByLabelText('Frame')).toHaveValue(7)
  })
})
