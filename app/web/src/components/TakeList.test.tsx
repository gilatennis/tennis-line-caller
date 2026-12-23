import { describe, expect, it, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import TakeList from './TakeList'
import type { Take } from '../types'

const TAKES: Take[] = [
  { id: '2026-12-21/17-00-00', mode: 'singles', cameras: [0, 1], has_detections: true, duration_s: 30.2 },
  { id: '2026-12-21/16-49-00', mode: 'singles', cameras: [0], has_detections: false, duration_s: 754 },
  { id: '2026-12-06/08-46-00', error: 'bad take.json', cameras: [], has_detections: false, duration_s: null },
]
const base = { takes: TAKES, selected: '2026-12-21/17-00-00', running: false, onSelect: () => {}, onDelete: () => {} }

describe('TakeList', () => {
  it('groups takes by day with time, length and state in plain words', () => {
    render(<TakeList {...base} />)
    expect(screen.getByText('21 December 2026')).toBeInTheDocument()
    expect(screen.getByText('6 December 2026')).toBeInTheDocument()
    const items = screen.getAllByTestId('take-item')
    expect(items).toHaveLength(3)
    expect(items[0]).toHaveTextContent('17:00:00')
    expect(items[0]).toHaveTextContent('30 s')
    expect(items[0]).toHaveTextContent('Ball positions saved')
    expect(items[1]).toHaveTextContent('12 min')
    expect(items[1]).toHaveTextContent('Ball not found yet')
    expect(items[2]).toHaveTextContent("Can't be read: bad take.json")
  })

  it('marks the chosen take and picks another on click', async () => {
    const onSelect = vi.fn()
    render(<TakeList {...base} onSelect={onSelect} />)
    const picks = screen.getAllByTestId('take-pick')
    expect(picks[0]).toHaveAttribute('aria-pressed', 'true')
    expect(picks[1]).toHaveAttribute('aria-pressed', 'false')
    await userEvent.click(picks[1])
    expect(onSelect).toHaveBeenCalledWith('2026-12-21/16-49-00')
  })

  it('cannot change take while a replay runs', () => {
    render(<TakeList {...base} running />)
    for (const p of screen.getAllByTestId('take-pick')) expect(p).toBeDisabled()
    expect(screen.queryByRole('button', { name: 'Delete take' })).toBeNull()
  })

  it('asks before deleting the chosen take', async () => {
    const onDelete = vi.fn()
    render(<TakeList {...base} onDelete={onDelete} />)
    await userEvent.click(screen.getByRole('button', { name: 'Delete take' }))
    const ask = screen.getByRole('alertdialog')
    expect(ask).toHaveTextContent('Delete the 17:00:00 take and its video?')
    await userEvent.click(within(ask).getByRole('button', { name: 'Keep it' }))
    expect(screen.queryByRole('alertdialog')).toBeNull()
    expect(onDelete).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: 'Delete take' }))
    await userEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Delete' }))
    expect(onDelete).toHaveBeenCalledWith('2026-12-21/17-00-00')
  })

  it('says so when there are no takes', () => {
    render(<TakeList {...base} takes={[]} selected={null} />)
    expect(screen.getByText('No takes yet.')).toBeInTheDocument()
  })

  it('a take without its videos yet cannot be opened; a cut-off one can be prepared', async () => {
    const onPrepare = vi.fn()
    const takes: Take[] = [{ ...TAKES[0], video: 'preparing' }, { ...TAKES[1], video: 'unfinished' }]
    const { rerender } = render(<TakeList {...base} selected={null} takes={takes} onPrepare={onPrepare} />)
    const [a, b] = screen.getAllByTestId('take-pick')
    expect(a).toHaveTextContent('Preparing the video…')
    expect(a).toBeDisabled()
    expect(b).toBeDisabled()
    await userEvent.click(screen.getByRole('button', { name: 'Prepare video' }))
    expect(onPrepare).toHaveBeenCalledWith(TAKES[1].id)
    rerender(<TakeList {...base} selected={null} takes={takes} running recording={TAKES[0].id} />)
    expect(screen.getAllByTestId('take-pick')[0]).toHaveTextContent('Recording now')
  })
})
