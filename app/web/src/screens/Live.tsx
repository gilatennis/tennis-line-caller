import { useEffect, useState } from 'react'
import * as api from '../api'
import type { PreviewStore } from '../previews'
import { liveRun, type View } from '../setup'
import type { Call, CameraTile, RunState, Streams } from '../types'
import Calibrate from './Calibrate'
import Replay from './Replay'

export type LiveStep = 'call' | 'calibrate'

interface Props {
  view: View
  step: LiveStep
  onStep: (s: LiveStep) => void
  run: RunState
  running: boolean
  calls: Call[]
  fresh: Call | null
  visible: boolean
  streams: Streams
  previews: PreviewStore
  calibrated: number
  onFit: () => void
  onCloseTake: () => void
}

/** The cameras' own screen: calibrate them, then call lines. Not offered while a take is open. */
export default function Live({ view, step, onStep, run, running, calls, fresh, visible, streams, previews, calibrated, onFit, onCloseTake }: Props) {
  const [cams, setCams] = useState<CameraTile[]>([])
  useEffect(() => {
    let live = true
    api.cameras().then((c) => { if (live) setCams(c) }, () => {}) // the server checks the calibration again at the start
    return () => { live = false }
  }, [calibrated])

  if (view === 'take') {
    return (
      <section className="panel">
        <p>A take is open. Close it to calibrate the cameras or call lines live.</p>
        <button onClick={onCloseTake} disabled={running}>Close the take</button>
      </section>
    )
  }
  if (view === 'record') return <section className="panel"><p>A take is being recorded. Stop it to call lines live.</p></section>
  return (
    <>
      <div className="live-steps" role="group" aria-label="Live calling steps">
        <button className={step === 'calibrate' ? 'active' : ''} aria-pressed={step === 'calibrate'} onClick={() => onStep('calibrate')}>1. Calibrate cameras</button>
        <button className={step === 'call' ? 'active' : ''} aria-pressed={step === 'call'} onClick={() => onStep('call')}>2. Call lines</button>
      </div>
      {step === 'calibrate'
        ? visible && <Calibrate running={running} streams={streams} previews={previews} calibrated={calibrated} onFit={onFit} />
        : <Replay live run={liveRun(run)} calls={calls} fresh={fresh} hasDetections={false} visible={visible} cams={cams} />}
    </>
  )
}
