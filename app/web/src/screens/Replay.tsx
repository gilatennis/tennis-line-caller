import { useRef, useState } from 'react'
import * as api from '../api'
import CallList from '../components/CallList'
import CourtMap from '../components/CourtMap'
import StillPanel from '../components/StillPanel'
import { dayName, isToday } from '../setup'
import { speak } from '../speech'
import type { Call, CameraTile, RunState, Source } from '../types'

interface Props {
  /** The chosen take's run (see runForTake). */
  run: RunState
  /** All calls known to the app (any run); only the current/last run's are shown. */
  calls: Call[]
  /** The latest call that arrived live over the WebSocket (not a refill); highlighted here (App speaks it). */
  fresh: Call | null
  /** The chosen take has saved ball positions, so the fast replay can run. */
  hasDetections: boolean
  /** False while another tab is showing; Replay stays mounted but must not flash calls that arrive meanwhile. */
  visible?: boolean
  /** Live calling tab: half choice and Start/Stop live calling instead of the replay buttons; no stills. */
  live?: boolean
  /** Live calling tab: the cameras with the calibration the calls would use. */
  cams?: CameraTile[]
}

/** Which court calibration the half's calls use. */
function LiveCalibration({ cams, half }: { cams: CameraTile[]; half: string }) {
  const mine = cams.filter((c) => c.half === half)
  const done = mine.filter((c) => c.calibrated)
  const day = mine[0]?.calib_day
  return (
    <div className="live-calibration" data-testid="live-calibration">
      {done.length < 2 || !day
        ? <span className="error">The {half} half needs calibrating: {done.length} of {mine.length} cameras done. Use step 1, Calibrate cameras.</span>
        : isToday(day)
          ? `Using today’s court calibration (${done.length} of ${mine.length} cameras).`
          : <span className="error">
              Using the court calibration from {dayName(day)}, not from today. If the cameras have moved since, the
              calls will be wrong: use step 1, Calibrate cameras.
            </span>}
    </div>
  )
}

export default function Replay({ run, calls, fresh, hasDetections, visible = true, live = false, cams = [] }: Props) {
  const [showRejected, setShowRejected] = useState(false)
  const [selected, setSelected] = useState<Call | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [half, setHalf] = useState<'near' | 'far'>('near')
  const [court, setCourt] = useState<'singles' | 'doubles'>('singles')
  const [starting, setStarting] = useState(false)
  const active = run.state === 'running' || run.state === 'stopping'
  const mine = calls.filter((c) => c.run_id === run.run_id)

  const initial = useRef(fresh) // App keeps `fresh` across tab switches; don't re-highlight it on remount
  if (!visible) initial.current = fresh // nor one that arrived while another tab was showing

  const start = (source: Source) => {
    setError(null)
    speak('') // the click unlocks speech in browsers that require a gesture
    api.startRun(source).then(() => setSelected(null), (e: Error) => setError(e.message))
  }
  const startLive = () => {
    setError(null)
    setStarting(true)
    speak('')
    api.startLive(half, court).then(
      () => { setSelected(null); setStarting(false) },
      (e: Error) => { setError(e.message); setStarting(false) },
    )
  }
  const stop = () => {
    setError(null)
    api.stopRun().then(() => {}, (e: Error) => setError(e.message))
  }

  const accepted = mine.filter((c) => !c.rejected)
  const last = accepted[accepted.length - 1] ?? null
  const isNew = !!last && !!fresh && fresh !== initial.current && fresh.run_id === last.run_id && fresh.event === last.event
  const fps = run.fps || 0
  const t = (n: number) => (fps ? (n / fps).toFixed(1) : '-')

  return (
    <section className="panel live">
      <div className="live-controls">
        {live ? (
          <>
            <fieldset className="half-choice" disabled={active || starting}>
              {(['near', 'far'] as const).map((h) => (
                <label key={h}>
                  <input type="radio" name="half" checked={(active ? run.half : half) === h} onChange={() => setHalf(h)} /> {h === 'near' ? 'Near' : 'Far'} half
                </label>
              ))}
            </fieldset>
            <fieldset className="half-choice" disabled={active || starting}>
              {(['singles', 'doubles'] as const).map((m) => (
                <label key={m}>
                  <input type="radio" name="court" checked={(active ? run.mode : court) === m} onChange={() => setCourt(m)} /> {m === 'singles' ? 'Singles' : 'Doubles'}
                </label>
              ))}
            </fieldset>
            <button className="primary" onClick={startLive} disabled={active || starting}>Start live calling</button>
            <button onClick={stop} disabled={!active}>Stop live calling</button>
            {starting && <span>Starting the cameras…</span>}
          </>
        ) : (
          <>
            <button className="primary" onClick={() => start('cache')} disabled={active || !hasDetections}>Replay with saved ball positions (fast)</button>
            <button onClick={() => start('detect')} disabled={active}>Find the ball again (slower)</button>
            <button onClick={stop} disabled={!active}>Stop replay</button>
          </>
        )}
        <label>
          <input type="checkbox" checked={showRejected} onChange={(e) => setShowRejected(e.target.checked)} /> show rejected
        </label>
        {run.state === 'error' && run.error && <span className="error">{run.error}</span>}
        {error && <span className="error">{error}</span>}
      </div>
      {live && cams.length > 0 && <LiveCalibration cams={cams} half={active && run.half ? run.half : half} />}
      {live ? (
        <div className="live-progress" data-testid="live-status">
          {active && run.live
            ? `${run.half === 'far' ? 'Far' : 'Near'} half: ${run.live.cameras.length} cameras, ${run.live.searched_fps} fps, ${run.live.lag_s == null ? '-' : run.live.lag_s.toFixed(1)} s behind`
            : active ? 'Waiting for the cameras…' : 'Not calling. Choose a half and press Start; quit main.py first.'}
          {active && run.live && run.live.clock_off.length > 0 && (
            <span className="error" data-testid="clock-off">
              Pi clock off on camera {run.live.clock_off.join(', ')}: its frames are left out
            </span>
          )}
        </div>
      ) : (
        <div className="live-progress">
          <progress role="progressbar" value={run.frame} max={run.n_frames || 1} aria-valuenow={run.frame} aria-valuemax={run.n_frames || 1} />
          <span>{t(run.frame)} / {t(run.n_frames)} s</span>
        </div>
      )}
      <div className="live-main">
        <div className="live-right">
        <CourtMap calls={mine} showRejected={showRejected} onSelect={setSelected} selected={selected} latest={last} />
        <div className="live-side">
          {/* keyed by the call, so the arrival highlight replays for each new one */}
          <div key={last ? `${last.run_id}:${last.event}` : 'none'} data-testid="last-call"
            className={`last-call${last ? (last.call === 'IN' ? ' in' : ' out') : ''}${isNew ? ' new' : ''}`}>
            {last ? (
              <>
                <span className="last-call-word">{last.call}</span>
                <span className="last-call-detail">
                  {last.t_s.toFixed(1)} s, {last.half} half{last.signed_distance == null ? '' : `, ${Math.abs(last.signed_distance * 100).toFixed(0)} cm ${last.signed_distance > 0 ? 'out' : 'in'}`}
                </span>
              </>
            ) : <span className="last-call-detail">No calls yet</span>}
          </div>
          <CallList calls={mine} showRejected={showRejected} onSelect={setSelected} selected={selected} />
          {selected && !live && (
            <StillPanel call={selected} />
          )}
        </div>
        </div>
      </div>
    </section>
  )
}
