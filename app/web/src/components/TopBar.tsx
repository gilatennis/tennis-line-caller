import { useEffect, useState } from 'react'
import * as api from '../api'
import { clockText, liveCalibration, positionName, takeParts, type View } from '../setup'
import type { SoundMode } from '../speech'
import type { CameraTile, Recording, RunState } from '../types'

export type Tab = 'cameras' | 'live' | 'record' | 'takes'
const TABS: { id: Tab; label: string }[] = [
  { id: 'cameras', label: 'Cameras' },
  { id: 'live', label: 'Live calling' },
  { id: 'record', label: 'Record' },
  { id: 'takes', label: 'Takes' },
]

interface Props {
  tab: Tab
  onTab: (t: Tab) => void
  run: RunState
  view: View
  recording: Recording
  /** The open take. */
  take: string | null
  onCloseTake: () => void
  onCalibrate: () => void
  sound: SoundMode
  onSound: (m: SoundMode) => void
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

export default function TopBar({ tab, onTab, run, view, recording, take, onCloseTake, onCalibrate, sound, onSound, calibrated = 0 }: Props) {
  const [bad, setBad] = useState<CameraTile[]>([])

  // Checked again after each fit, so the chip clears once the camera is calibrated. A take needs none of this.
  const cameras = view !== 'take' && view !== 'record'
  useEffect(() => {
    if (!cameras) { setBad([]); return }
    let live = true
    api.cameras().then((c) => { if (live) setBad(c.filter((x) => !liveCalibration(x).good)) }, () => { if (live) setBad([]) })
    return () => { live = false }
  }, [cameras, calibrated])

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
        <button className="setup-chip" onClick={onCalibrate}>{chipText(bad)}</button>
      )}
      {recording.recording && (
        <span className="recording" data-testid="recording">● Recording {clockText(recording.elapsed_s)}</span>
      )}
      {view === 'take' && take && (
        <span className="open-take" data-testid="open-take">
          Viewing take {takeParts(take).day}, {takeParts(take).time}
          <button onClick={onCloseTake} disabled={run.state === 'running' || run.state === 'stopping'}>Close</button>
        </span>
      )}
      <label className="sound">
        Calls{' '}
        <select aria-label="Call sound" value={sound} onChange={(e) => onSound(e.target.value as SoundMode)}>
          <option value="speech">Speech</option>
          <option value="clips">Clips</option>
        </select>
      </label>
      {status && <span className="run-state" data-testid="run-state">{status}</span>}
      {run.state === 'error' && run.error && <span className="error">{run.error}</span>}
    </header>
  )
}
