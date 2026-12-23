import { useEffect, useMemo, useState } from 'react'
import * as api from '../api'
import { gridSlots } from '../layout'
import { camAccuracy, liveCalibration, positionName } from '../setup'
import type { CameraTile, DiscoveredCamera, RunState } from '../types'

/** Newest preview Blob per camera; tiles subscribe individually so previews never re-render App. */
export interface PreviewStore {
  publish: (cam: number, jpeg: Blob) => void
  subscribe: (cam: number, fn: (jpeg: Blob) => void) => () => void
}

export function createPreviewStore(): PreviewStore {
  const subs = new Map<number, Set<(b: Blob) => void>>()
  return {
    publish: (cam, jpeg) => subs.get(cam)?.forEach((fn) => fn(jpeg)),
    subscribe: (cam, fn) => {
      if (!subs.has(cam)) subs.set(cam, new Set())
      subs.get(cam)!.add(fn)
      return () => { subs.get(cam)?.delete(fn) }
    },
  }
}

/** Object URL of the newest preview for `cam` (null until one arrives); revokes the previous one. */
function usePreviewUrl(store: PreviewStore, cam: number, active: boolean): string | null {
  const [url, setUrl] = useState<string | null>(null)
  useEffect(() => {
    if (!active) return
    let current: string | null = null
    const unsub = store.subscribe(cam, (blob) => {
      const next = URL.createObjectURL(blob)
      if (current) URL.revokeObjectURL(current)
      current = next
      setUrl(next)
    })
    return () => {
      unsub()
      if (current) URL.revokeObjectURL(current)
      setUrl(null)
    }
  }, [store, cam, active])
  return active ? url : null
}

function frameSrc(cam: number, take: string | null) {
  return api.cameraFrameUrl(cam, take ?? undefined)
}

interface Status { kind: 'still' | 'live' | 'unused' | 'warn'; label: string }

/** What a tile's picture is right now, so a still, a live view and an unused camera are told apart. */
function tileStatus(cam: CameraTile, running: boolean, run?: RunState): Status {
  if (!running) return { kind: 'still', label: 'Still from the take' }
  if (run?.source !== 'live') return { kind: 'live', label: 'Replay' }
  if (run.half && cam.half !== run.half) return { kind: 'unused', label: 'Not in this run' }
  if (run.live?.clock_off.includes(cam.id)) return { kind: 'warn', label: 'Clock off: left out' }
  return { kind: 'live', label: 'Live' }
}

function Tile({ cam, slot, take, running, run, previews, onOpen }: {
  cam: CameraTile | null
  slot: { row: number; col: number; colSpan: number }
  take: string | null
  running: boolean
  run?: RunState
  previews: PreviewStore
  onOpen: (id: number) => void
}) {
  const live = usePreviewUrl(previews, cam?.id ?? -1, running && !!cam?.has_video)
  const style = { gridRow: slot.row, gridColumn: `${slot.col} / span ${slot.colSpan}` }
  const wide = slot.colSpan > 1 ? ' wide' : '' // the baseline cameras span both columns
  if (!cam || !cam.has_video) {
    return (
      <div className={`cam-tile offline${wide}`} data-testid="cam-tile" data-position={cam?.position ?? ''} style={style}>
        <div className="cam-title">{cam ? `${positionName(cam.position)} (cam ${cam.id})` : 'No camera'}</div>
        <div className="cam-body">Offline: no video in this take</div>
      </div>
    )
  }
  const status = tileStatus(cam, running, run)
  const unused = status.kind === 'unused'
  const src = running ? live : frameSrc(cam.id, take)
  const liveCalling = running && run?.source === 'live'
  const acc = liveCalling && take ? liveCalibration(cam, take) : camAccuracy(cam)
  return (
    <button className={`cam-tile${wide}${unused ? ' offline' : ''}`} data-testid="cam-tile" data-position={cam.position} style={style} disabled={unused} onClick={() => onOpen(cam.id)}>
      <div className="cam-title">
        <span>{positionName(cam.position)} <span className="cam-id">cam {cam.id}</span></span>
        <span className={`cam-status ${status.kind}`}>{status.label}</span>
      </div>
      {unused
        ? <div className="cam-body">Live calling is running on the {run?.half} half only.</div>
        : src ? <img src={src} alt={`camera ${cam.id}`} /> : <div className="cam-body">waiting for preview</div>}
      <div className="cam-meta">
        {/* the frame rate is the take's video, not the live stream */}
        {!liveCalling && <span>{cam.fps != null ? `${Math.round(cam.fps)} fps` : 'Frame rate unknown'}</span>}
        <span className={acc.good ? '' : 'redo'}>{acc.label}</span>
      </div>
    </button>
  )
}

function Large({ cam, take, running, previews, onClose }: {
  cam: CameraTile; take: string | null; running: boolean; previews: PreviewStore; onClose: () => void
}) {
  const live = usePreviewUrl(previews, cam.id, running)
  const src = running ? live : frameSrc(cam.id, take)
  return (
    <div className="cam-large" data-testid="cam-large" onClick={onClose}>
      <div className="cam-title">{positionName(cam.position)} (cam {cam.id})</div>
      {src ? <img src={src} alt={`camera ${cam.id} large`} /> : <div className="cam-body">waiting for preview</div>}
    </div>
  )
}

interface Props {
  take: string | null
  running: boolean
  /** The current run: tells which half is live and which cameras are left out. */
  run?: RunState
  previews: PreviewStore
  /** Bumped by App after a calibration fit, so the accuracy shown here is fetched again. */
  calibrated?: number
}

export default function CameraGrid({ take, running, run, previews, calibrated = 0 }: Props) {
  const [cams, setCams] = useState<CameraTile[]>([])
  const [error, setError] = useState<string | null>(null)
  const [open, setOpen] = useState<number | null>(null)
  const [found, setFound] = useState<DiscoveredCamera[] | null>(null)
  const [finding, setFinding] = useState(false)

  useEffect(() => {
    if (!take) { setCams([]); return }
    let cancelled = false
    setError(null)
    api.cameras(take).then(
      (c) => { if (!cancelled) setCams(c) },
      (e: Error) => { if (!cancelled) setError(e.message) },
    )
    return () => { cancelled = true }
  }, [take, calibrated])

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
      {!take && <p>Choose a take on the Takes screen to see its cameras.</p>}
      {openCam && <Large cam={openCam} take={take} running={running} previews={previews} onClose={() => setOpen(null)} />}
      {cams.length > 0 && <div className="cam-grid">
        {slots.map((s) => (
          <Tile key={s.row * 10 + s.col} cam={s.cam} slot={s} take={take} running={running} run={run} previews={previews} onOpen={setOpen} />
        ))}
      </div>}
    </div>
  )
}
