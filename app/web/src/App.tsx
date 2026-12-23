import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import TopBar, { type Tab } from './components/TopBar'
import { connect, mergeCalls } from './ws'
import { announce, loadSoundMode, saveSoundMode, type SoundMode } from './speech'
import { createVoice, type Voice } from './voice'
import * as api from './api'
import Calibrate from './screens/Calibrate'
import Takes from './screens/Takes'
import CameraGrid, { createPreviewStore } from './components/CameraGrid'
import { IDLE_RUN, liveRun } from './setup'
import Replay from './screens/Replay'
import type { Call, RunState, Settings, Take } from './types'

export default function App() {
  const [tab, setTab] = useState<Tab>('takes')
  const [run, setRun] = useState<RunState>(IDLE_RUN)
  const [calls, setCalls] = useState<Call[]>([])
  const [fresh, setFresh] = useState<Call | null>(null)
  const [settings, setSettings] = useState<Settings | null>(null)
  const [takes, setTakes] = useState<Take[]>([])
  const [error, setError] = useState<string | null>(null)
  const take = settings?.take ?? null
  const takeRef = useRef(take) // read by the message handler, which is set up once
  takeRef.current = take
  const [calibrated, setCalibrated] = useState(0) // bumped after each fit so camera accuracy is fetched again
  const running = run.state === 'running' || run.state === 'stopping'
  const previews = useMemo(createPreviewStore, [])
  const fail = useCallback((e: Error) => setError(e.message), [])
  const loadTakes = useCallback(() => api.takes().then(setTakes, fail), [fail])
  const runId = useRef<number | null>(null) // the current run, read synchronously by the message handler
  const voice = useRef<Voice | null>(null) // only one of this browser's app tabs speaks the calls
  const [sound, setSound] = useState<SoundMode>(loadSoundMode)
  const soundRef = useRef(sound) // read by the message handler, which is set up once
  const onSound = useCallback((m: SoundMode) => { soundRef.current = m; setSound(m); saveSoundMode(m) }, [])

  useEffect(() => {
    void loadTakes()
    api.settings().then(setSettings, fail)
  }, [loadTakes, fail])

  const putSettings = (body: { take?: string; mode?: string }) => {
    setError(null)
    api.putSettings(body).then(setSettings, fail)
  }
  const deleteTake = (id: string) => {
    setError(null)
    api.deleteTake(id).then(() => {
      setTakes((ts) => ts.filter((t) => t.id !== id))
      // The server un-chooses it too and says so over /ws, but don't let the screens use a gone take meanwhile.
      setSettings((st) => (st && st.take === id ? { ...st, take: null, take_mode: null } : st))
    }, fail)
  }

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
            setRun((r) => ({ ...r, frame: m.frame, n_frames: m.n_frames, live: m.live ?? r.live }))
          } else if (m.type === 'settings') {
            const { type: _t, ...s } = m
            void _t
            // A take chosen (or deleted) in another tab may be missing from, or gone from, this tab's list.
            if (s.take !== takeRef.current) void loadTakes()
            setSettings(s)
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
    [previews, loadTakes],
  )

  return (
    <div className="app">
      <TopBar tab={tab} onTab={setTab} run={run} take={take} calibrated={calibrated} />
      <main>
        {/* Cameras and Takes stay mounted while hidden, so Find cameras results, the chosen call and the replay survive a tab switch */}
        <div hidden={tab !== 'cameras'}>
          <section className="panel cameras">
            <CameraGrid take={take} running={running} run={run} previews={previews} calibrated={calibrated} />
          </section>
        </div>
        <div hidden={tab !== 'takes'}>
          <Takes
            takes={takes} settings={settings} run={run} running={running} calls={calls} fresh={fresh} visible={tab === 'takes'}
            sound={sound} onSound={onSound} error={error}
            onSelect={(t) => putSettings({ take: t })} onMode={(m) => putSettings({ mode: m })} onDelete={deleteTake}
          />
        </div>
        <div hidden={tab !== 'live'}>
          <Replay live run={liveRun(run)} calls={calls} fresh={fresh} hasDetections={false} visible={tab === 'live'} calibrationTake={take} />
        </div>
        {tab === 'calibrate' && <Calibrate take={take} running={running} calibrated={calibrated} onFit={() => setCalibrated((n) => n + 1)} />}
      </main>
    </div>
  )
}
