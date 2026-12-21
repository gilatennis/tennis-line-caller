import { useRef, useState } from 'react'
import * as api from '../api'
import CallList from '../components/CallList'
import CourtMap from '../components/CourtMap'
import StillPanel from '../components/StillPanel'
import { speak } from '../speech'
import type { Call, RunState, Source } from '../types'

interface Props {
  run: RunState
  /** All calls known to the app (any run); only the current/last run's are shown. */
  calls: Call[]
  /** The latest call that arrived live over the WebSocket (not a refill); flashed here (App speaks it). */
  fresh: Call | null
  /** The chosen take has saved ball positions, so the fast replay can run. */
  hasDetections: boolean
  /** The chosen take; a replay of any other take is not shown here. */
  take: string | null
  /** False while another tab is showing; Replay stays mounted but must not flash calls that arrive meanwhile. */
  visible?: boolean
}

export default function Replay({ run: anyRun, calls, fresh, hasDetections, take, visible = true }: Props) {
  const run = anyRun.take == null || anyRun.take === take ? anyRun : { ...anyRun, run_id: null, frame: 0, n_frames: 0 }
  const [showRejected, setShowRejected] = useState(false)
  const [selected, setSelected] = useState<Call | null>(null)
  const [error, setError] = useState<string | null>(null)
  const active = run.state === 'running' || run.state === 'stopping'
  const mine = calls.filter((c) => c.run_id === run.run_id)

  const initial = useRef(fresh) // App keeps `fresh` across tab switches; don't re-flash it on remount
  if (!visible) initial.current = fresh // nor one that arrived while another tab was showing

  const start = (source: Source) => {
    setError(null)
    speak('') // the click unlocks speech in browsers that require a gesture
    api.startRun(source).then(() => setSelected(null), (e: Error) => setError(e.message))
  }
  const stop = () => {
    setError(null)
    api.stopRun().then(() => {}, (e: Error) => setError(e.message))
  }

  const flash = fresh && fresh !== initial.current && fresh.run_id === run.run_id && !fresh.rejected ? fresh : null
  const fps = run.fps || 0
  const t = (n: number) => (fps ? (n / fps).toFixed(1) : '-')

  return (
    <section className="panel live">
      <div className="live-controls">
        <button className="primary" onClick={() => start('cache')} disabled={active || !hasDetections}>Replay with saved ball positions (fast)</button>
        <button onClick={() => start('detect')} disabled={active}>Find the ball again (slower)</button>
        <button onClick={stop} disabled={!active}>Stop replay</button>
        <label>
          <input type="checkbox" checked={showRejected} onChange={(e) => setShowRejected(e.target.checked)} /> show rejected
        </label>
        {run.state === 'error' && run.error && <span className="error">{run.error}</span>}
        {error && <span className="error">{error}</span>}
      </div>
      <div className="live-progress">
        <progress role="progressbar" value={run.frame} max={run.n_frames || 1} aria-valuenow={run.frame} aria-valuemax={run.n_frames || 1} />
        <span>{t(run.frame)} / {t(run.n_frames)} s</span>
      </div>
      {flash && (
        <div key={`${flash.run_id}:${flash.event}`} className={`call-flash ${flash.call === 'IN' ? 'in' : 'out'}`} data-testid="call-flash">
          {flash.call}
        </div>
      )}
      <div className="live-main">
        <div className="live-right">
        <CourtMap calls={mine} showRejected={showRejected} onSelect={setSelected} selected={selected} />
        <div className="live-side">
          <CallList calls={mine} showRejected={showRejected} onSelect={setSelected} selected={selected} />
          {selected && (
            <StillPanel call={selected} />
          )}
        </div>
        </div>
      </div>
    </section>
  )
}
