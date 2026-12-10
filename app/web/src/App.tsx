import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import TopBar, { type Tab } from './components/TopBar'
import { connect, mergeCalls } from './ws'
import { announce, loadSoundMode, saveSoundMode, type SoundMode } from './speech'
import { createVoice, type Voice } from './voice'
import Calibrate from './screens/Calibrate'
import Live from './screens/Live'
import History from './screens/History'
import { createPreviewStore } from './components/CameraGrid'
import type { Call, RunState, Settings } from './types'

const IDLE: RunState = {
  state: 'idle', run_id: null, take: null, mode: null, source: null,
  frame: 0, n_frames: 0, fps: null, error: null, status: null,
}

export default function App() {
  const [tab, setTab] = useState<Tab>('live')
  const [run, setRun] = useState<RunState>(IDLE)
  const [calls, setCalls] = useState<Call[]>([])
  const [fresh, setFresh] = useState<Call | null>(null)
  const [take, setTake] = useState<string | null>(null)
  const [pushed, setPushed] = useState<Settings | null>(null) // settings changed by any tab, via the WebSocket
  const running = run.state === 'running' || run.state === 'stopping'
  const previews = useMemo(createPreviewStore, [])
  const onSettings = useCallback((s: Settings) => setTake(s.take), [])
  const runId = useRef<number | null>(null) // the current run, read synchronously by the message handler
  const voice = useRef<Voice | null>(null) // only one of this browser's app tabs speaks the calls
  const [sound, setSound] = useState<SoundMode>(loadSoundMode)
  const soundRef = useRef(sound) // read by the message handler, which is set up once
  const onSound = useCallback((m: SoundMode) => { soundRef.current = m; setSound(m); saveSoundMode(m) }, [])

  useEffect(() => {
    const v = createVoice()
    voice.current = v
    return () => { v.close(); if (voice.current === v) voice.current = null }
  }, [])

  useEffect(
    () =>
      connect(
        (m, replay) => {
          if (m.type === 'run_state') {
            const { type: _t, ...state } = m
            void _t
            runId.current = state.run_id
            setRun(state)
          } else if (m.type === 'progress') {
            setRun((r) => ({ ...r, frame: m.frame, n_frames: m.n_frames }))
          } else if (m.type === 'settings') {
            const { type: _t, ...s } = m
            void _t
            setTake(s.take)
            setPushed(s)
          } else {
            const { type: _t, ...call } = m
            void _t
            setCalls((cs) => mergeCalls(cs, [call]))
            if (!replay) {
              setFresh(call)
              // Spoken here, once per live message, whichever screen is showing, by the one tab of this
              // browser that holds the voice (replayed refills never are).
              const speaker = voice.current?.isSpeaker() ?? true
              if (speaker && call.run_id === runId.current && !call.rejected) announce(call.call, soundRef.current)
            }
          }
        },
        previews.publish,
      ),
    [previews],
  )

  return (
    <div className="app">
      <TopBar tab={tab} onTab={setTab} run={run} onSettings={onSettings} pushed={pushed} sound={sound} onSound={onSound} />
      <main>
        {/* Live stays mounted while hidden, so its enlarged camera, Find cameras results and selection survive a tab switch */}
        <div hidden={tab !== 'live'}>
          <Live run={run} calls={calls} fresh={fresh} take={take} running={running} previews={previews} visible={tab === 'live'} />
        </div>
        {tab === 'live' ? null : tab === 'calibrate' ? (
          <Calibrate take={take} running={running} />
        ) : tab === 'history' ? (
          <History refreshKey={run.state === 'idle' || run.state === 'error' ? run.run_id : -1} />
        ) : (
          <section className="panel">{tab} screen (placeholder)</section>
        )}
      </main>
    </div>
  )
}
