import TakeList from '../components/TakeList'
import { runForTake, takeParts as parts } from '../setup'
import type { SoundMode } from '../speech'
import type { Call, RunState, Settings, Take } from '../types'
import History from './History'
import Replay from './Replay'

function heading(id: string) {
  const { day, time } = parts(id)
  return `${day}, ${time}`
}

interface Props {
  takes: Take[]
  settings: Settings | null
  run: RunState
  /** A replay is running or stopping. */
  running: boolean
  calls: Call[]
  fresh: Call | null
  visible: boolean
  sound: SoundMode
  onSound: (m: SoundMode) => void
  onSelect: (take: string) => void
  onMode: (mode: 'singles' | 'doubles') => void
  onDelete: (take: string) => void
  error: string | null
}

export default function Takes({ takes, settings, run, running, calls, fresh, visible, sound, onSound, onSelect, onMode, onDelete, error }: Props) {
  const take = takes.find((t) => t.id === settings?.take) ?? null

  return (
    <section className="panel takes">
      <aside className="takes-side">
        <TakeList takes={takes} selected={take?.id ?? null} running={running} onSelect={onSelect} onDelete={onDelete} />
      </aside>
      <div className="takes-main">
        {error && <p className="error" role="alert">{error}</p>}
        {!take ? (
          <p>Choose a take to replay it.</p>
        ) : (
          <>
            <div className="take-head">
              <h2>{heading(take.id)}</h2>
              <span className="modes" role="group" aria-label="Court">
                {(['singles', 'doubles'] as const).map((m) => (
                  <button key={m} className={settings?.mode === m ? 'active' : ''} disabled={running} onClick={() => onMode(m)}>
                    {m === 'singles' ? 'Singles' : 'Doubles'}
                  </button>
                ))}
              </span>
              {settings?.take_mode && settings.take_mode !== settings.mode && (
                <span className="mismatch">Filmed as {settings.take_mode}</span>
              )}
              <label className="sound">
                Calls spoken as{' '}
                <select aria-label="Call sound" value={sound} onChange={(e) => onSound(e.target.value as SoundMode)}>
                  <option value="speech">Speech</option>
                  <option value="clips">Clips</option>
                </select>
              </label>
            </div>
            <Replay run={runForTake(run, take.id)} calls={calls} fresh={fresh} hasDetections={take.has_detections} visible={visible} />
          </>
        )}
        <h3>Earlier replays</h3>
        <History refreshKey={run.state === 'idle' || run.state === 'error' ? run.run_id : -1} />
      </div>
    </section>
  )
}
