import { useState } from 'react'
import { takeParts as parts } from '../setup'
import type { Take } from '../types'

function length(s: number | null) {
  if (s == null) return null
  return s < 90 ? `${Math.round(s)} s` : `${Math.floor(s / 60)} min`
}

function state(t: Take, recording: boolean) {
  if (t.error) return `Can't be read: ${t.error}`
  if (recording) return 'Recording now'
  if (t.video === 'preparing') return 'Preparing the video…'
  if (t.video === 'unfinished') return 'Video not prepared'
  return t.has_detections ? 'Ball positions saved' : 'Ball not found yet'
}

interface Props {
  takes: Take[]
  selected: string | null
  /** A replay is running: the take can't change or be deleted. */
  running: boolean
  onSelect: (id: string) => void
  onDelete: (id: string) => void
  onPrepare?: (id: string) => void
  /** The take being recorded. */
  recording?: string | null
}

export default function TakeList({ takes, selected, running, onSelect, onDelete, onPrepare, recording = null }: Props) {
  const [asking, setAsking] = useState<string | null>(null)
  if (takes.length === 0) return <p className="take-empty">No takes yet.</p>

  const days: { day: string; takes: Take[] }[] = []
  for (const t of takes) {
    const { day } = parts(t.id)
    if (days[days.length - 1]?.day !== day) days.push({ day, takes: [] })
    days[days.length - 1].takes.push(t)
  }

  return (
    <nav className="take-list" aria-label="Takes">
      {days.map((d) => (
        <section key={d.day}>
          <h3 className="take-day">{d.day}</h3>
          {d.takes.map((t) => {
            const { time } = parts(t.id)
            const sel = t.id === selected
            const len = length(t.duration_s)
            return (
              <div key={t.id} className={`take-item${t.error ? ' bad' : ''}`} data-testid="take-item">
                <button className="take-pick" data-testid="take-pick" aria-pressed={sel} disabled={running || (t.video ?? 'ready') !== 'ready'} onClick={() => onSelect(t.id)}>
                  <span className="take-time">{time}</span>
                  {len && <span className="take-len">{len}</span>}
                  <span className="take-state">{state(t, t.id === recording)}</span>
                </button>
                {t.video === 'unfinished' && !running && <button onClick={() => onPrepare?.(t.id)}>Prepare video</button>}
                {sel && !running && (asking === t.id ? (
                  <div className="take-confirm" role="alertdialog" aria-label="Delete take">
                    <p>Delete the {time} take and its video?</p>
                    <button className="danger" onClick={() => { setAsking(null); onDelete(t.id) }}>Delete</button>
                    <button onClick={() => setAsking(null)}>Keep it</button>
                  </div>
                ) : (
                  <button className="take-delete" onClick={() => setAsking(t.id)}>Delete take</button>
                ))}
              </div>
            )
          })}
        </section>
      ))}
    </nav>
  )
}
