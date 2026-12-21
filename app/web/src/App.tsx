import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import TopBar, { type Tab } from './components/TopBar'
import { connect, mergeCalls } from './ws'
import { announce, loadSoundMode, saveSoundMode, type SoundMode } from './speech'
import { createVoice, type Voice } from './voice'
import * as api from './api'
import Calibrate from './screens/Calibrate'
import Takes from './screens/Takes'
import CameraGrid, { createPreviewStore } from './components/CameraGrid'
import type { Call, RunState, Settings, Take } from './types'

const IDLE: RunState = {
  state: 'idle', run_id: null, take: null, mode: null, source: null,
  frame: 0, n_frames: 0, fps: null, error: null, status: null,
}

export default function App() {
  const [tab, setTab] = useState<Tab>('takes')
  const [run, setRun] = useState<RunState>(IDLE)
  const [calls, setCalls] = useState<Call[]>([])
  const [fresh, setFresh] = useState<Call | null>(null)
  const [settings, setSettings] = useState<Settings | null>(null)
  const [takes, setTakes] = useState<Take[]>([])
  const [error, setError] = useState<string | null>(null)
  const take = settings?.take ?? null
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
    api.deleteTake(id).then(() => loadTakes(), fail)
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
            setRun((r) => ({ ...r, frame: m.frame, n_frames: m.n_frames }))
          } else if (m.type === 'settings') {
            const { type: _t, ...s } = m
            void _t
            setSettings(s)
            void loadTakes() // a newly selected take may be new to this tab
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
      <TopBar tab={tab} onTab={setTab} run={run} take={take} />
      <main>
        {/* Cameras and Takes stay mounted while hidden, so Find cameras results, the chosen call and the replay survive a tab switch */}
        <div hidden={tab !== 'cameras'}>
          <section className="panel cameras">
            <CameraGrid take={take} running={running} previews={previews} />
          </section>
        </div>
        <div hidden={tab !== 'takes'}>
          <Takes
            takes={takes} settings={settings} run={run} calls={calls} fresh={fresh} visible={tab === 'takes'}
            sound={sound} onSound={onSound} error={error}
            onSelect={(t) => putSettings({ take: t })} onMode={(m) => putSettings({ mode: m })} onDelete={deleteTake}
          />
        </div>
        {tab === 'calibrate' && <Calibrate take={take} running={running} />}
      </main>
    </div>
  )
}
