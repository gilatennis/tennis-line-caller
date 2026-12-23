import { useState } from 'react'
import * as api from '../api'
import CameraGrid from '../components/CameraGrid'
import type { PreviewStore } from '../previews'
import { positionName, takeParts, type View } from '../setup'
import type { CameraTile, Recording, RunState, Streams } from '../types'
import Calibrate from './Calibrate'

const LOW_DISK_MIN = 30

interface Props {
  view: View
  recording: Recording
  onRecording: (r: Recording) => void
  run: RunState
  running: boolean
  streams: Streams
  clockOff: number[]
  previews: PreviewStore
  calibrated: number
  onFit: () => void
  onCloseTake: () => void
}

/** Record a take from all cameras. Its lines come from the day's calibration, made in step 1. */
export default function Record({ view, recording: rec, onRecording, run, running, streams, clockOff, previews, calibrated, onFit, onCloseTake }: Props) {
  const [step, setStep] = useState<'record' | 'calibrate'>('record')
  const [mode, setMode] = useState<'singles' | 'doubles'>('singles')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [cams, setCams] = useState<CameraTile[]>([])

  if (view === 'take') {
    return (
      <section className="panel">
        <p>A take is open. Close it to record a new one.</p>
        <button onClick={onCloseTake} disabled={running}>Close the take</button>
      </section>
    )
  }
  if (view === 'live') return <section className="panel"><p>Live calling is running. Stop it to record a take.</p></section>

  const send = (fn: () => Promise<Recording>) => {
    setBusy(true)
    setError(null)
    fn().then(onRecording, (e: Error) => setError(e.message)).finally(() => setBusy(false))
  }
  const on = rec.recording
  const name = (id: number) => { const c = cams.find((x) => x.id === id); return c ? positionName(c.position) : `camera ${id}` }
  const ids = Object.keys(streams).map(Number)
  const away = ids.filter((i) => streams[i] !== 'streaming')
  const off = clockOff.filter((i) => streams[i] === 'streaming')
  const none = away.length === ids.length // also before the first answer
  const list = (l: number[]) => l.map(name).join('; ')

  return (
    <>
      <div className="live-steps" role="group" aria-label="Recording steps">
        <button className={step === 'calibrate' ? 'active' : ''} aria-pressed={step === 'calibrate'} disabled={on} onClick={() => setStep('calibrate')}>1. Calibrate cameras</button>
        <button className={step === 'record' ? 'active' : ''} aria-pressed={step === 'record'} onClick={() => setStep('record')}>2. Record</button>
      </div>
      {step === 'calibrate' && !on ? (
        <Calibrate running={running} streams={streams} previews={previews} calibrated={calibrated} onFit={onFit} />
      ) : (
        <section className="panel">
          <div className="record-controls">
            {on
              ? <button className="danger" disabled={busy} onClick={() => send(api.stopRecording)}>{busy ? 'Stopping…' : 'Stop recording'}</button>
              : <button disabled={busy || none} onClick={() => send(() => api.startRecording(mode))}>Record</button>}
            <fieldset className="half-choice" disabled={on || busy} aria-label="Match type">
              <span>Match type (can be changed later in Takes):</span>
              {(['singles', 'doubles'] as const).map((m) => (
                <label key={m}>
                  <input type="radio" name="record-court" checked={(on ? rec.mode : mode) === m} onChange={() => setMode(m)} /> {m === 'singles' ? 'Singles' : 'Doubles'}
                </label>
              ))}
            </fieldset>
            {on && <span>{rec.minutes_left < LOW_DISK_MIN
              ? <span className="error">Disk space for about {Math.floor(rec.minutes_left)} more minutes</span>
              : 'You can close this page: recording goes on.'}</span>}
          </div>
          {(error ?? rec.error) && <p className="error" role="alert">{error ?? rec.error}</p>}
          {!on && rec.saved && (
            <p role="status">Saved as the {takeParts(rec.saved).time} take. Its video is being prepared; it opens from Takes when that is done.</p>
          )}
          {away.length > 0 && <p className="error">{on ? 'Not recording' : 'Would not be recorded'}: {list(away)}.</p>}
          {off.length > 0 && <p className="error">Clock off, so the video would not line up: {list(off)}. This normally clears within a minute.</p>}
          <CameraGrid view={view} take={null} run={run} running={running} streams={streams} clockOff={clockOff} previews={previews} calibrated={calibrated} onCameras={setCams} />
        </section>
      )}
    </>
  )
}
