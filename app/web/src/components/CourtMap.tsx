import { useEffect, useState } from 'react'
import * as api from '../api'
import type { CameraTile, Call } from '../types'

// Metres; copied from linecaller/core/court.py (SINGLES_HALF_WIDTH, DOUBLES_HALF_WIDTH, HALF_LENGTH, SERVICE_LINE_Z).
// x runs sideline to sideline, z baseline to baseline, origin at court centre.
// Drawn as seen from behind the near baseline: near end (z > 0) at the bottom and +x on the LEFT
// (the same view as linecaller/calls/call_lines.py's court_map.png), so every x is negated when drawn.
export const COURT = { singlesHalfWidth: 4.115, doublesHalfWidth: 5.485, halfLength: 11.885, serviceLineZ: 6.4 }

// Where each rig position sits, in court metres (same x/z as above). Schematic: the calibration is a
// homography per camera and gives no camera position, so these mark which side and end each camera
// covers, not its measured spot. LEFT/RIGHT are as seen from behind the near baseline (+x is left).
const NET_X = COURT.doublesHalfWidth + 1.5
const END_Z = COURT.halfLength + 1.6 // close enough to the baseline that the 'cam N' label fits inside the map
export const CAMERA_SPOTS: Record<string, { x: number; z: number }> = {
  BASELINE_NEAR: { x: 0, z: END_Z },
  NET_NEAR_LEFT: { x: NET_X, z: 1 },
  NET_NEAR_RIGHT: { x: -NET_X, z: 1 },
  NET_FAR_LEFT: { x: NET_X, z: -1 },
  NET_FAR_RIGHT: { x: -NET_X, z: -1 },
  BASELINE_FAR: { x: 0, z: -END_Z },
}

const PAD = 3.2
const SCALE = 30 // px per metre
const W = (COURT.doublesHalfWidth + PAD) * 2
const H = (COURT.halfLength + PAD) * 2

export interface CallsViewProps {
  calls: Call[]
  showRejected: boolean
  onSelect?: (c: Call) => void
  selected?: Call | null
  /** The newest call, ringed so it stands out from the earlier dots. */
  latest?: Call | null
}

export default function CourtMap({ calls, showRejected, onSelect, selected, latest }: CallsViewProps) {
  const { singlesHalfWidth: s, doublesHalfWidth: d, halfLength: l, serviceLineZ: sv } = COURT
  const line = { stroke: '#fff', strokeWidth: 0.06, fill: 'none' }
  const [cams, setCams] = useState<CameraTile[]>([])
  useEffect(() => {
    let live = true
    api.cameras().then((c) => { if (live) setCams(c) }, () => {}) // markers are decoration: no list, no markers
    return () => { live = false }
  }, [])
  const shown = calls.filter((c) => c.x != null && c.z != null && (showRejected || !c.rejected))
  const is = (a: Call | null | undefined, c: Call) => !!a && a.run_id === c.run_id && a.event === c.event
  // With a newest call, the earlier bounces fade so it stands out; a call picked in the list stays bright.
  const strength = (c: Call) => (!latest || is(latest, c) || is(selected, c) ? 1 : 0.35) * (c.rejected ? 0.4 : 1)
  return (
    <svg
      className="court-map"
      data-testid="court-map"
      viewBox={`${-W / 2} ${-H / 2} ${W} ${H}`}
      width={W * SCALE}
      height={H * SCALE}
    >
      <rect x={-W / 2} y={-H / 2} width={W} height={H} fill="var(--court)" />
      <rect x={-d} y={-l} width={2 * d} height={2 * l} {...line} />
      <rect x={-s} y={-l} width={2 * s} height={2 * l} {...line} />
      <line x1={-s} y1={-sv} x2={s} y2={-sv} {...line} />
      <line x1={-s} y1={sv} x2={s} y2={sv} {...line} />
      <line x1={0} y1={-sv} x2={0} y2={sv} {...line} />
      <line x1={-d - 0.4} y1={0} x2={d + 0.4} y2={0} stroke="#ddd" strokeWidth={0.1} />
      {cams.filter((c) => CAMERA_SPOTS[c.position]).map((c) => {
        const p = CAMERA_SPOTS[c.position]
        return (
          <g key={c.id} data-testid="camera-mark" data-cam={c.id}>
            <circle cx={-p.x} cy={p.z} r={0.45} fill="#246" stroke="#9cf" strokeWidth={0.08} />
            <text x={-p.x} y={p.z + (p.z > 0 ? 1.2 : -0.75)} fontSize={0.8} fill="#cde" textAnchor="middle">cam {c.id}</text>
          </g>
        )
      })}
      {shown.map((c) => (
        <circle
          key={`${c.run_id}:${c.event}`}
          data-testid="court-dot"
          data-call={c.call}
          cx={-(c.x as number)}
          cy={c.z as number}
          r={is(selected, c) ? 0.4 : 0.25}
          fill={c.call === 'IN' ? 'var(--in-fill)' : 'var(--out-fill)'}
          opacity={strength(c)}
          stroke={is(selected, c) ? '#fff' : 'none'}
          strokeWidth={0.08}
          style={onSelect ? { cursor: 'pointer' } : undefined}
          onClick={onSelect ? () => onSelect(c) : undefined}
        />
      ))}
      {latest && latest.x != null && latest.z != null && (
        <circle data-testid="latest-ring" cx={-latest.x} cy={latest.z} r={0.6} fill="none" stroke="#fff" strokeWidth={0.1} pointerEvents="none" />
      )}
    </svg>
  )
}
