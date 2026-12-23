import { useEffect, useState } from 'react'
import * as api from '../api'
import { needsCalibrating, positionName } from '../setup'
import type { CameraTile, RunState } from '../types'

export type Tab = 'cameras' | 'live' | 'takes' | 'calibrate'
const TABS: { id: Tab; label: string }[] = [
  { id: 'cameras', label: 'Cameras' },
  { id: 'live', label: 'Live calling' },
  { id: 'takes', label: 'Takes' },
  { id: 'calibrate', label: 'Calibrate' },
]

interface Props {
  tab: Tab
  onTab: (t: Tab) => void
  run: RunState
  /** The chosen take; its cameras' calibration decides the setup chip. */
  take: string | null
  /** Bumped by App after a calibration fit, so the chip is checked again. */
  calibrated?: number
}

function chipText(bad: CameraTile[]) {
  return bad.length === 1 ? `${positionName(bad[0].position)} needs calibrating` : `${bad.length} cameras need calibrating`
}

function runText(run: RunState) {
  if (run.source === 'live') {
    if (run.state === 'running') return `Live: ${run.half ?? 'one'} half`
    if (run.state === 'stopping') return 'Stopping live calling'
    if (run.state === 'error') return 'Live calling failed'
    return null
  }
  if (run.state === 'running') return `Replaying${run.n_frames > 0 ? ` ${run.frame}/${run.n_frames}` : ''}`
  if (run.state === 'stopping') return 'Stopping replay'
  if (run.state === 'error') return 'Replay failed'
  return null
}

export default function TopBar({ tab, onTab, run, take, calibrated = 0 }: Props) {
  const [bad, setBad] = useState<CameraTile[]>([])

  // Checked again after each fit, so the chip clears once the camera is calibrated.
  useEffect(() => {
    if (!take) { setBad([]); return }
    let live = true
    api.cameras(take).then((c) => { if (live) setBad(needsCalibrating(c)) }, () => { if (live) setBad([]) })
    return () => { live = false }
  }, [take, calibrated])

  const status = runText(run)
  return (
    <header className="topbar">
      <span className="brand">Line caller</span>
      <nav>
        {TABS.map((t) => (
          <button key={t.id} className={t.id === tab ? 'active' : ''} aria-current={t.id === tab ? 'page' : undefined} onClick={() => onTab(t.id)}>
            {t.label}
          </button>
        ))}
      </nav>
      {bad.length > 0 && (
        <button className="setup-chip" onClick={() => onTab('calibrate')}>{chipText(bad)}</button>
      )}
      {status && <span className="run-state" data-testid="run-state">{status}</span>}
      {run.state === 'error' && run.error && <span className="error">{run.error}</span>}
    </header>
  )
}
