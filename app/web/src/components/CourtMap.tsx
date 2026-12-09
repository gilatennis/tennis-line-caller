import type { Call } from '../types'

// Metres; copied from processing/court.py (SINGLES_HALF_WIDTH, DOUBLES_HALF_WIDTH, HALF_LENGTH, SERVICE_LINE_Z).
// x runs sideline to sideline, z baseline to baseline, origin at court centre; near end (z > 0) is drawn at the bottom.
export const COURT = { singlesHalfWidth: 4.115, doublesHalfWidth: 5.485, halfLength: 11.885, serviceLineZ: 6.4 }

const PAD = 1.5
const SCALE = 30 // px per metre
const W = (COURT.doublesHalfWidth + PAD) * 2
const H = (COURT.halfLength + PAD) * 2

export interface CallsViewProps {
  calls: Call[]
  showRejected: boolean
  onSelect?: (c: Call) => void
  selected?: Call | null
}

export default function CourtMap({ calls, showRejected, onSelect, selected }: CallsViewProps) {
  const { singlesHalfWidth: s, doublesHalfWidth: d, halfLength: l, serviceLineZ: sv } = COURT
  const line = { stroke: '#fff', strokeWidth: 0.06, fill: 'none' }
  const shown = calls.filter((c) => c.x != null && c.z != null && (showRejected || !c.rejected))
  return (
    <svg
      className="court-map"
      data-testid="court-map"
      viewBox={`${-W / 2} ${-H / 2} ${W} ${H}`}
      width={W * SCALE}
      height={H * SCALE}
    >
      <rect x={-W / 2} y={-H / 2} width={W} height={H} fill="#1d4d2b" />
      <rect x={-d} y={-l} width={2 * d} height={2 * l} {...line} />
      <rect x={-s} y={-l} width={2 * s} height={2 * l} {...line} />
      <line x1={-s} y1={-sv} x2={s} y2={-sv} {...line} />
      <line x1={-s} y1={sv} x2={s} y2={sv} {...line} />
      <line x1={0} y1={-sv} x2={0} y2={sv} {...line} />
      <line x1={-d - 0.4} y1={0} x2={d + 0.4} y2={0} stroke="#ddd" strokeWidth={0.1} />
      {shown.map((c) => (
        <circle
          key={`${c.run_id}:${c.event}`}
          data-testid="court-dot"
          data-call={c.call}
          cx={c.x as number}
          cy={c.z as number}
          r={selected && selected.run_id === c.run_id && selected.event === c.event ? 0.4 : 0.25}
          fill={c.call === 'IN' ? '#3c3' : '#e33'}
          opacity={c.rejected ? 0.4 : 1}
          stroke={selected && selected.run_id === c.run_id && selected.event === c.event ? '#fff' : 'none'}
          strokeWidth={0.08}
          style={onSelect ? { cursor: 'pointer' } : undefined}
          onClick={onSelect ? () => onSelect(c) : undefined}
        />
      ))}
    </svg>
  )
}
