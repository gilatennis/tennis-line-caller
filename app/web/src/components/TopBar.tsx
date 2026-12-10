import { useEffect, useState } from 'react'
import * as api from '../api'
import type { SoundMode } from '../speech'
import type { RunState, Settings, Take } from '../types'

export type Tab = 'calibrate' | 'live' | 'history'
const TABS: { id: Tab; label: string }[] = [
  { id: 'calibrate', label: 'Calibrate' },
  { id: 'live', label: 'Live' },
  { id: 'history', label: 'History' },
]

interface Props {
  tab: Tab
  onTab: (t: Tab) => void
  run: RunState
  onSettings?: (s: Settings) => void
  /** Settings broadcast over the WebSocket after a change in any tab; shown as they arrive. */
  pushed?: Settings | null
  /** How calls are announced in this browser. */
  sound?: SoundMode
  onSound?: (m: SoundMode) => void
}

export default function TopBar({ tab, onTab, run, onSettings, pushed, sound = 'speech', onSound }: Props) {
  const [takes, setTakes] = useState<Take[]>([])
  const [settings, setSettings] = useState<Settings | null>(null)
  const [error, setError] = useState<string | null>(null)
  const running = run.state === 'running' || run.state === 'stopping'

  useEffect(() => {
    api.takes().then(setTakes, (e: Error) => setError(e.message))
    api.settings().then((s) => { setSettings(s); onSettings?.(s) }, (e: Error) => setError(e.message))
  }, [onSettings])

  useEffect(() => {
    if (!pushed) return
    setSettings(pushed)
    api.takes().then(setTakes, (e: Error) => setError(e.message)) // a newly selected take may be new to this tab
  }, [pushed])

  const update = (body: { take?: string; mode?: string }) => {
    setError(null)
    api.putSettings(body).then((s) => { setSettings(s); onSettings?.(s) }, (e: Error) => setError(e.message))
  }

  return (
    <header className="topbar">
      <nav>
        {TABS.map((t) => (
          <button key={t.id} className={t.id === tab ? 'active' : ''} onClick={() => onTab(t.id)}>{t.label}</button>
        ))}
      </nav>
      <select
        aria-label="Take"
        value={settings?.take ?? ''}
        disabled={running}
        onChange={(e) => update({ take: e.target.value })}
      >
        {!settings?.take && <option value="">(no take)</option>}
        {takes.map((t) => (
          <option key={t.id} value={t.id}>
            {t.id}{t.error ? ` (error: ${t.error})` : t.mode ? ` [${t.mode}]` : ''}
          </option>
        ))}
      </select>
      <span className="modes">
        {(['singles', 'doubles'] as const).map((m) => (
          <button
            key={m}
            className={settings?.mode === m ? 'active' : ''}
            disabled={running}
            onClick={() => update({ mode: m })}
          >
            {m === 'singles' ? 'Singles' : 'Doubles'}
          </button>
        ))}
        {settings?.take_mode && <span className="take-mode">take: {settings.take_mode}</span>}
      </span>
      {onSound && (
        <label className="sound">
          Sound{' '}
          <select aria-label="Call sound" value={sound} onChange={(e) => onSound(e.target.value as SoundMode)}>
            <option value="speech">Speech</option>
            <option value="clips">Clips</option>
          </select>
        </label>
      )}
      <span className={`run-state ${run.state}`}>
        {run.state}{running && run.n_frames > 0 ? ` ${run.frame}/${run.n_frames}` : ''}
      </span>
      {running && run.take && (
        <span className="run-info" data-testid="run-info" title="take and mode of the running run">
          {run.take}{run.mode ? ` · ${run.mode}` : ''}
        </span>
      )}
      {run.state === 'error' && run.error && <span className="error">{run.error}</span>}
      {error && <span className="error" role="alert">{error}</span>}
    </header>
  )
}
