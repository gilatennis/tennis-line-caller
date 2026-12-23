import type { CalibView, CameraTile } from '../types'
import { CAMERA_SPOTS, COURT } from './CourtMap'

// Where each camera is mounted and what it faces (docs/camera-positions.md); left and right as seen from
// behind the near baseline. `aim` is a court point in its viewing direction.
const PLACES: Record<string, { text: string; aim: { x: number; z: number } }> = {
  BASELINE_NEAR: { text: 'behind the middle of the near baseline, facing the net', aim: { x: 0, z: 0 } },
  NET_NEAR_LEFT: { text: 'at the left net post, facing the near half', aim: { x: 0, z: 8 } },
  NET_NEAR_RIGHT: { text: 'at the right net post, facing the near half', aim: { x: 0, z: 8 } },
  NET_FAR_LEFT: { text: 'at the left net post, facing the far half', aim: { x: 0, z: -8 } },
  NET_FAR_RIGHT: { text: 'at the right net post, facing the far half', aim: { x: 0, z: -8 } },
  BASELINE_FAR: { text: 'behind the middle of the far baseline, facing the net', aim: { x: 0, z: 0 } },
}
const W = (COURT.doublesHalfWidth + 3.2) * 2
const H = (COURT.halfLength + 3.2) * 2
const REACH = 7 // metres: length of the drawn view
const SPREAD = 0.5 // radians to each side; a sketch, not the lens angle

/** The drawn viewing direction: a wedge from the camera towards its aim (x is negated, as on the court map). */
function wedge(position: string): string {
  const p = CAMERA_SPOTS[position], { aim } = PLACES[position]
  const a = Math.atan2(aim.z - p.z, -(aim.x - p.x))
  const tip = (b: number) => `${-p.x + REACH * Math.cos(b)} ${p.z + REACH * Math.sin(b)}`
  return `M${-p.x} ${p.z}L${tip(a - SPREAD)}A${REACH} ${REACH} 0 0 1 ${tip(a + SPREAD)}Z`
}

/** The court with the six cameras, the one being calibrated highlighted, and the chosen point or line. */
export default function CalibMap({ view, sel, cams, cam, disabled, onCam }: {
  view: CalibView | null
  sel: { kind: 'point' | 'line'; name: string } | null
  cams: CameraTile[]
  cam: number | null
  disabled: boolean
  onCam: (id: number) => void
}) {
  const known = cams.filter((c) => CAMERA_SPOTS[c.position])
  const chosen = known.find((c) => c.id === cam)
  const pt = sel?.kind === 'point' ? view?.key_pts_xz[sel.name] : undefined
  return (
    <figure className="calib-map">
      <svg viewBox={`${-W / 2} ${-H / 2} ${W} ${H}`} data-testid="calib-map">
        <rect x={-W / 2} y={-H / 2} width={W} height={H} fill="var(--court)" />
        {chosen && <path d={wedge(chosen.position)} fill="#ff0" opacity={0.25} />}
        {Object.entries(view?.line_geom ?? {}).map(([n, [a, b]]) => {
          const hl = sel?.kind === 'line' && sel.name === n
          return <line key={n} x1={-a[0]} y1={a[1]} x2={-b[0]} y2={b[1]} stroke={hl ? '#ff0' : '#fff'} strokeWidth={hl ? 0.3 : 0.1} />
        })}
        <line x1={-COURT.doublesHalfWidth - 0.4} y1={0} x2={COURT.doublesHalfWidth + 0.4} y2={0} stroke="#8cf" strokeWidth={0.12} />
        {pt && <circle cx={-pt[0]} cy={pt[1]} r={0.45} fill="#f33" stroke="#ff0" strokeWidth={0.15} />}
        {known.map((c) => {
          const p = CAMERA_SPOTS[c.position], on = c.id === cam
          return (
            <g key={c.id} data-testid="calib-cam" data-cam={c.id} aria-current={on || undefined}
               style={disabled ? undefined : { cursor: 'pointer' }} onClick={disabled ? undefined : () => onCam(c.id)}>
              <title>{`cam ${c.id}`}</title>
              <circle cx={-p.x} cy={p.z} r={0.85} fill={on ? '#ff0' : '#246'} stroke={on ? '#000' : '#9cf'} strokeWidth={0.1} />
              <text x={-p.x} y={p.z + 0.4} fontSize={1.15} fontWeight={600} fill={on ? '#000' : '#fff'} textAnchor="middle">{c.id}</text>
            </g>
          )
        })}
        <text x={-W / 2 + 0.4} y={-H / 2 + 1.2} fontSize={1} fill="#cde">far</text>
        <text x={-W / 2 + 0.4} y={H / 2 - 0.5} fontSize={1} fill="#cde">near</text>
      </svg>
      {chosen && <figcaption>Cam {chosen.id} is {PLACES[chosen.position].text}. Left and right are as seen from behind the near baseline.</figcaption>}
    </figure>
  )
}
