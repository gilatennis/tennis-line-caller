import { useEffect, useState } from 'react'
import TopBar, { type Tab } from './components/TopBar'
import { connect, mergeCalls } from './ws'
import type { Call, RunState } from './types'

const IDLE: RunState = {
  state: 'idle', run_id: null, take: null, mode: null, source: null,
  frame: 0, n_frames: 0, fps: null, error: null, status: null,
}

export default function App() {
  const [tab, setTab] = useState<Tab>('cameras')
  const [run, setRun] = useState<RunState>(IDLE)
  const [calls, setCalls] = useState<Call[]>([])

  useEffect(
    () =>
      connect(
        (m) => {
          if (m.type === 'run_state') {
            const { type: _t, ...state } = m
            void _t
            setRun(state)
          } else if (m.type === 'progress') {
            setRun((r) => ({ ...r, frame: m.frame, n_frames: m.n_frames }))
          } else {
            const { type: _t, ...call } = m
            void _t
            setCalls((cs) => mergeCalls(cs, [call]))
          }
        },
        () => { /* previews are consumed by the Cameras screen (later task) */ },
      ),
    [],
  )

  return (
    <div className="app">
      <TopBar tab={tab} onTab={setTab} run={run} />
      <main>
        <section className="panel">
          {tab} screen (placeholder){tab === 'live' ? `: ${calls.length} calls` : ''}
        </section>
      </main>
    </div>
  )
}
