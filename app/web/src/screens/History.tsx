import { useEffect, useState } from 'react'
import * as api from '../api'
import CallList from '../components/CallList'
import CourtMap from '../components/CourtMap'
import StillPanel from '../components/StillPanel'
import type { Call, RunDetail, RunRow } from '../types'

interface Props {
  /** Changes when the app's run finishes, so the list reloads. (The list also loads on mount, i.e. when the tab opens.) */
  refreshKey: number | null
}

/** Server times carry an offset (UTC); show them in the browser's local time. */
const when = (iso: string | null) => {
  if (!iso) return '-'
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString()
}

export default function History({ refreshKey }: Props) {
  const [rows, setRows] = useState<RunRow[]>([])
  const [openId, setOpenId] = useState<number | null>(null)
  const [detail, setDetail] = useState<RunDetail | null>(null)
  const [showRejected, setShowRejected] = useState(false)
  const [selected, setSelected] = useState<Call | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let live = true
    api.runs().then(
      (r) => { if (live) { setRows(r.slice().sort((a, b) => b.id - a.id)); setError(null) } },
      (e: Error) => { if (live) setError(e.message) },
    )
    return () => { live = false }
  }, [refreshKey])

  useEffect(() => {
    setDetail(null)
    setSelected(null)
    if (openId == null) return
    let live = true // drop a stale response if another run was opened meanwhile
    api.run(openId).then(
      (d) => { if (live) setDetail(d) },
      (e: Error) => { if (live) setError(e.message) },
    )
    return () => { live = false }
  }, [openId])

  return (
    <section className="panel history">
      {error && <div className="error">{error}</div>}
      <table className="history-runs">
        <thead>
          <tr><th>#</th><th>When</th><th>Take</th><th>Mode</th><th>Source</th><th>Status</th><th>Calls</th></tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id} data-testid="run-row" className={r.id === openId ? 'sel' : ''} onClick={() => setOpenId(r.id)}>
              <td data-testid="run-id">{r.id}</td>
              <td>{when(r.started_at)}</td>
              <td>{r.take}</td>
              <td>
                {r.mode}
                {r.take_mode && r.take_mode !== r.mode && (
                  <span className="mismatch" data-testid="mode-mismatch"> ({r.mode}, take says {r.take_mode})</span>
                )}
              </td>
              <td>{r.source}</td>
              <td>{r.status}</td>
              <td>{r.n_events}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {openId != null && (
        <>
          <label>
            <input type="checkbox" checked={showRejected} onChange={(e) => setShowRejected(e.target.checked)} /> show rejected
          </label>
          {detail && (
            <div className="live-main">
              <CourtMap calls={detail.calls} showRejected={showRejected} onSelect={setSelected} selected={selected} />
              <div className="live-side">
                <CallList calls={detail.calls} showRejected={showRejected} onSelect={setSelected} selected={selected} />
                {/* a live run's times do not match the chosen take's video */}
                {selected && detail.source !== 'live' && <StillPanel call={selected} />}
              </div>
            </div>
          )}
        </>
      )}
    </section>
  )
}
