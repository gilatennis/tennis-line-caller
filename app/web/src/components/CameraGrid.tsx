import { useEffect, useMemo, useState } from 'react'
import * as api from '../api'
import { gridSlots } from '../layout'
import { usePreviewUrl, type PreviewStore } from '../previews'
import { camAccuracy, liveCalibration, positionName, type View } from '../setup'
import { streamText } from '../streams'
import type { CameraTile, DiscoveredCamera, RunState, Streams } from '../types'

interface Shown {
  /** Where the picture comes from; none = the text is shown instead. */
  picture: 'stream' | 'still' | 'none'
  kind: 'still' | 'live' | 'unused' | 'warn'
  label: string
  text: string
}

/** What a tile shows. Idle and live calling show the cameras; only an open take shows its own pictures. */
function shown(cam: CameraTile, { view, running, run, streams, clockOff }: Pick<Props, 'view' | 'running' | 'run' | 'streams' | 'clockOff'>): Shown {
  if (view === 'live') {
    if (run.half && cam.half !== run.half) {
      return { picture: 'none', kind: 'unused', label: 'Not in this run', text: `Live calling is running on the ${run.half} half only.` }
    }
    const off = run.live?.clock_off.includes(cam.id)
    return { picture: 'stream', kind: off ? 'warn' : 'live', label: off ? 'Clock off: left out' : 'Live', text: 'Waiting for the camera…' }
  }
  if (view === 'take') {
    if (!cam.has_video) return { picture: 'none', kind: 'unused', label: '', text: 'No video in this take' }
    return running
      ? { picture: 'stream', kind: 'live', label: 'Replay', text: 'Waiting for the replay…' }
      : { picture: 'still', kind: 'still', label: 'Still from the take', text: '' }
  }
  const state = streams[cam.id]
  const rec = view === 'record'
  if (state === 'streaming') {
    const off = clockOff?.includes(cam.id)
    return { picture: 'stream', kind: off ? 'warn' : 'live', label: off ? 'Clock off' : rec ? 'Recording' : 'Streaming', text: 'Connecting…' }
  }
  return { picture: 'none', kind: rec ? 'warn' : 'unused', label: rec ? 'Not recording' : '', text: streamText(state) }
}

function usePicture(cam: CameraTile | null, s: Shown | null, take: string | null, previews: PreviewStore) {
  const live = usePreviewUrl(previews, cam?.id ?? -1, s?.picture === 'stream')
  return cam && s?.picture === 'still' ? api.cameraFrameUrl(cam.id, take ?? undefined) : live
}

type TileProps = Omit<Props, 'calibrated' | 'onCameras'>

function Tile({ cam, slot, onOpen, ...p }: TileProps & {
  cam: CameraTile | null
  slot: { row: number; col: number; colSpan: number }
  onOpen: (id: number) => void
}) {
  const s = cam && shown(cam, p)
  const src = usePicture(cam, s, p.take, p.previews)
  const style = { gridRow: slot.row, gridColumn: `${slot.col} / span ${slot.colSpan}` }
  const wide = slot.colSpan > 1 ? ' wide' : '' // the baseline cameras span both columns
  if (!cam || !s) {
    return (
      <div className={`cam-tile offline${wide}`} data-testid="cam-tile" data-position="" style={style}>
        <div className="cam-title">No camera</div>
      </div>
    )
  }
  const none = s.picture === 'none'
  const acc = p.view === 'take' ? camAccuracy(cam) : liveCalibration(cam)
  return (
    <button className={`cam-tile${wide}${none ? ' offline' : ''}`} data-testid="cam-tile" data-position={cam.position} style={style} disabled={none} onClick={() => onOpen(cam.id)}>
      <div className="cam-title">
        <span>{positionName(cam.position)} <span className="cam-id">cam {cam.id}</span></span>
        {s.label && <span className={`cam-status ${s.kind}`}>{s.label}</span>}
      </div>
      {src ? <img src={src} alt={`camera ${cam.id}`} /> : <div className="cam-body">{s.text}</div>}
      <div className="cam-meta">
        {/* a frame rate is known for a take's video only */}
        {p.view === 'take' && cam.has_video && <span>{cam.fps != null ? `${Math.round(cam.fps)} fps` : 'Frame rate unknown'}</span>}
        <span className={acc.good ? '' : 'redo'}>{acc.label}</span>
      </div>
    </button>
  )
}

function Large({ cam, onClose, ...p }: TileProps & { cam: CameraTile; onClose: () => void }) {
  const s = shown(cam, p)
  const src = usePicture(cam, s, p.take, p.previews)
  return (
    <div className="cam-large" data-testid="cam-large" onClick={onClose}>
      <div className="cam-title">{positionName(cam.position)} (cam {cam.id})</div>
      {src ? <img src={src} alt={`camera ${cam.id} large`} /> : <div className="cam-body">{s.text}</div>}
    </div>
  )
}

interface Props {
  view: View
  /** The open take; only used in the take view. */
  take: string | null
  run: RunState
  running: boolean
  /** The idle streams' states, by camera. */
  streams: Streams
  /** Streaming cameras whose Pi clock is off. */
  clockOff?: number[]
  previews: PreviewStore
  /** Bumped by App after a calibration fit, so the accuracy shown here is fetched again. */
  calibrated?: number
  onCameras?: (cams: CameraTile[]) => void
}

export default function CameraGrid({ calibrated = 0, onCameras, ...p }: Props) {
  const [cams, setCams] = useState<CameraTile[]>([])
  const [error, setError] = useState<string | null>(null)
  const [open, setOpen] = useState<number | null>(null)
  const [found, setFound] = useState<DiscoveredCamera[] | null>(null)
  const [finding, setFinding] = useState(false)
  const take = p.view === 'take' ? p.take ?? p.run.take : null

  useEffect(() => {
    let cancelled = false
    setError(null)
    api.cameras(take ?? undefined).then(
      (c) => { if (!cancelled) { setCams(c); onCameras?.(c) } },
      (e: Error) => { if (!cancelled) setError(e.message) },
    )
    return () => { cancelled = true }
  }, [take, calibrated, onCameras])

  const slots = useMemo(() => gridSlots(cams), [cams])
  const openCam = cams.find((c) => c.id === open) ?? null

  const find = () => {
    setFinding(true)
    setError(null)
    api.discover().then(setFound, (e: Error) => setError(e.message)).finally(() => setFinding(false))
  }

  return (
    <div className="cam-panel">
      <div className="cam-actions">
        <button onClick={find} disabled={finding}>{finding ? 'Finding…' : 'Find cameras'}</button>
        {error && <span className="error" role="alert">{error}</span>}
      </div>
      {found && (
        <ul className="cam-found">
          {found.map((d) => (
            <li key={d.id}>
              cam {d.id} ({d.position}): {d.available ? `available${d.ip ? ` at ${d.ip}` : ''}` : 'unavailable'} [{d.state}]
            </li>
          ))}
        </ul>
      )}
      {openCam && <Large {...p} take={take} cam={openCam} onClose={() => setOpen(null)} />}
      {cams.length > 0 && <div className="cam-grid">
        {slots.map((s) => (
          <Tile key={s.row * 10 + s.col} {...p} take={take} cam={s.cam} slot={s} onOpen={setOpen} />
        ))}
      </div>}
    </div>
  )
}
