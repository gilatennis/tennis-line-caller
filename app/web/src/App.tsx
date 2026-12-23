import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import TopBar, { type Tab } from './components/TopBar'
import { connect, mergeCalls } from './ws'
import { announce, loadSoundMode, saveSoundMode, type SoundMode } from './speech'
import { createVoice, type Voice } from './voice'
import * as api from './api'
import Live, { type LiveStep } from './screens/Live'
import Record from './screens/Record'
import Takes from './screens/Takes'
import CameraGrid from './components/CameraGrid'
import { createPreviewStore } from './previews'
import { IDLE_RUN, NOT_RECORDING, viewMode } from './setup'
import { toStreams, useStreams } from './streams'
import type { Call, Recording, RunState, Settings, Take } from './types'

export default function App() {
  const [tab, setTab] = useState<Tab>('cameras')
  const [step, setStep] = useState<LiveStep>('call')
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
  const [recording, setRecording] = useState<Recording>(NOT_RECORDING)
  const view = viewMode(run, take, recording.recording)
  // settings first: a take left open in another tab must not start the cameras for a moment
  const watched = useStreams(settings !== null && view === 'idle' && (tab === 'cameras' || tab === 'record' || (tab === 'live' && step === 'calibrate')))
  const camStates = recording.recording ? recording.cameras : watched
  const streams = useMemo(() => toStreams(camStates), [camStates])
  const clockOff = useMemo(() => camStates.filter((c) => c.clock_off).map((c) => c.id), [camStates])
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

  // A new take shows up in the list once recording ends, and again when its video is ready.
  useEffect(() => { if (recording.saved) void loadTakes() }, [recording.saved, loadTakes])
  const preparing = takes.some((t) => t.video === 'preparing')
  useEffect(() => {
    if (!preparing || recording.recording) return
    const t = setInterval(() => void loadTakes(), 4000)
    return () => clearInterval(t)
  }, [preparing, recording.recording, loadTakes])

  const prepareTake = (id: string) => {
    setError(null)
    api.prepareTake(id).then(loadTakes, fail)
  }
  const putSettings = (body: { take?: string | null; mode?: string }) => {
    setError(null)
    api.putSettings(body).then(setSettings, fail)
  }
  const closeTake = () => putSettings({ take: null })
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
          } else if (m.type === 'recording') {
            const { type: _t, ...rec } = m
            void _t
            setRecording(rec)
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
      <TopBar tab={tab} onTab={setTab} run={run} view={view} recording={recording} take={take} calibrated={calibrated}
        sound={sound} onSound={onSound} onCloseTake={closeTake} onCalibrate={() => { setStep('calibrate'); setTab('live') }} />
      <main>
        {/* Cameras and Takes stay mounted while hidden, so Find cameras results, the chosen call and the replay survive a tab switch */}
        <div hidden={tab !== 'cameras'}>
          <section className="panel cameras">
            <CameraGrid view={view} take={take} running={running} run={run} streams={streams} clockOff={clockOff} previews={previews} calibrated={calibrated} />
          </section>
        </div>
        <div hidden={tab !== 'takes'}>
          <Takes
            takes={takes} settings={settings} run={run} running={running} calls={calls} fresh={fresh} visible={tab === 'takes'}
            error={error}
            onSelect={(t) => putSettings({ take: t })} onMode={(m) => putSettings({ mode: m })} onDelete={deleteTake}
            onPrepare={prepareTake} recording={recording.take}
          />
        </div>
        {tab === 'record' && (
          <Record
            view={view} recording={recording} onRecording={setRecording} run={run} running={running} streams={streams} clockOff={clockOff}
            previews={previews} calibrated={calibrated} onFit={() => setCalibrated((n) => n + 1)} onCloseTake={closeTake}
          />
        )}
        <div hidden={tab !== 'live'}>
          <Live
            view={view} step={step} onStep={setStep} run={run} running={running} calls={calls} fresh={fresh} visible={tab === 'live'}
            streams={streams} previews={previews} calibrated={calibrated} onFit={() => setCalibrated((n) => n + 1)} onCloseTake={closeTake}
          />
        </div>
      </main>
    </div>
  )
}
