import type { Call } from '../types'
import type { CallsViewProps } from './CourtMap'

const same = (a?: Call | null, b?: Call | null) => !!a && !!b && a.run_id === b.run_id && a.event === b.event

/** Calls newest first: time, half, call, signed distance (negative = inside), delay. */
export default function CallList({ calls, showRejected, onSelect, selected }: CallsViewProps) {
  const rows = calls.filter((c) => showRejected || !c.rejected).slice().reverse()
  return (
    <table className="call-list">
      <thead>
        <tr><th>Time</th><th>Half</th><th>Call</th><th>Dist</th><th>Delay</th></tr>
      </thead>
      <tbody>
        {rows.map((c) => (
          <tr
            key={`${c.run_id}:${c.event}`}
            data-testid="call-row"
            className={`${c.rejected ? 'rejected' : ''} ${same(c, selected) ? 'sel' : ''}`}
            title={c.rejected || undefined}
            onClick={onSelect ? () => onSelect(c) : undefined}
          >
            <td>{c.t_s.toFixed(2)} s</td>
            <td>{c.half}</td>
            <td className={c.call === 'IN' ? 'in' : 'out'}>{c.call}</td>
            <td>{c.signed_distance == null ? '-' : `${(c.signed_distance * 100).toFixed(0)} cm`}</td>
            <td>{c.delay_s.toFixed(1)} s</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}
