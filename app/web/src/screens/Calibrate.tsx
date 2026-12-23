import { useCallback, useEffect, useRef, useState } from 'react'
import * as api from '../api'
import { usePreviewUrl, type PreviewStore } from '../previews'
import { accuracyLabel, GOOD_PX, liveCalibration, positionName } from '../setup'
import { streamText } from '../streams'
import type { CalibFit, CalibView, CameraTile, Streams } from '../types'

const LOUPE_R = 20
const LOUPE_PX = 240

type Sel = { kind: 'point' | 'line'; name: string }

function Diagram({ view, sel }: { view: CalibView; sel: Sel | null }) {
  const ref = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const c = ref.current
    const g = c?.getContext?.('2d')
    if (!c || !g) return
    const D = 5.485, Lh = 11.885, m = 18
    const sx = (c.width - 2 * m) / (2 * D), sz = (c.height - 2 * m) / (2 * Lh)
    const X = (x: number) => m + (D - x) * sx
    const Z = (z: number) => m + (z + Lh) * sz
    g.clearRect(0, 0, c.width, c.height)
    for (const [n, [a, b]] of Object.entries(view.line_geom)) {
      const hl = sel?.kind === 'line' && sel.name === n
      g.strokeStyle = hl ? '#ff0' : '#fff'
      g.lineWidth = hl ? 4 : 1.5
      g.beginPath(); g.moveTo(X(a[0]), Z(a[1])); g.lineTo(X(b[0]), Z(b[1])); g.stroke()
    }
    g.lineWidth = 1; g.strokeStyle = '#8cf'
    g.beginPath(); g.moveTo(X(-D), Z(0)); g.lineTo(X(D), Z(0)); g.stroke()
    g.fillStyle = '#8cf'; g.font = '11px sans-serif'; g.fillText('net', X(D) - 20, Z(0) - 3)
    g.fillStyle = '#ccc'
    g.fillText('far baseline (Z -)', m, 11)
    g.fillText('near baseline (Z +)', m, c.height - 4)
    if (sel?.kind === 'point' && view.key_pts_xz[sel.name]) {
      const [x, z] = view.key_pts_xz[sel.name]
      g.fillStyle = '#f33'; g.strokeStyle = '#ff0'; g.lineWidth = 2
      g.beginPath(); g.arc(X(x), Z(z), 7, 0, 7); g.fill(); g.stroke()
    }
  }, [view, sel])
  return <canvas ref={ref} className="calib-diag" width={250} height={360} />
}

export default function Calibrate({ running, streams, previews, calibrated = 0, onFit }: {
  running: boolean
  /** The idle camera streams: a picture can be taken of a streaming camera. */
  streams: Streams
  previews: PreviewStore
  /** Bumped by App after each fit, so the picker's accuracy is fetched again. */
  calibrated?: number
  /** Called after a fit is saved, so the other screens fetch the cameras' accuracy again. */
  onFit?: () => void
}) {
  const [camList, setCamList] = useState<CameraTile[]>([])
  const [camSel, setCam] = useState<number | null>(null)
  const cam = camSel ?? -1
  const gen = useRef(0) // bumped whenever the camera changes; stale async results are dropped
  const [view, setView] = useState<CalibView | null>(null)
  const [sel, setSel] = useState<Sel | null>(null)
  const [fit, setFit] = useState<CalibFit | null>(null)
  const [overlay, setOverlay] = useState<number | null>(null) // cache-bust counter; null = hidden
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [scale, setScale] = useState(1)
  const [natural, setNatural] = useState<[number, number]>([0, 0])
  const bust = useRef(0)
  const img = useRef<HTMLImageElement>(null)
  const loupe = useRef<HTMLCanvasElement>(null)
  const [loupeOn, setLoupeOn] = useState(false)
  const off = running || busy
  const streaming = camSel !== null && streams[camSel] === 'streaming'
  const preview = usePreviewUrl(previews, cam, streaming && !!view && !view.has_still)

  const fail = (e: unknown) => setErr(e instanceof Error ? e.message : String(e))
  const applyView = (v: CalibView) => {
    setView(v)
    setFit(null)
    setOverlay(null)
  }

  useEffect(() => {
    let ignore = false
    api.cameras().then((l) => {
      if (ignore) return
      setCamList(l)
      setCam((c) => (c !== null && l.some((x) => x.id === c) ? c : (l[0]?.id ?? null)))
    }, (e) => { if (!ignore) setErr(e instanceof Error ? e.message : String(e)) })
    return () => { ignore = true }
  }, [calibrated])

  const load = useCallback(async () => {
    if (camSel === null) return
    const g = gen.current
    try {
      const v = await api.calibration(camSel)
      if (g !== gen.current) return
      setView(v)
      setFit(v.has_overlay ? v.cal : null) // without one, the fit was made on an earlier picture
      setOverlay(v.has_overlay ? ++bust.current : null)
      setErr(null)
    } catch (e) { if (g === gen.current) fail(e) }
  }, [camSel])

  useEffect(() => { gen.current++; setView(null); setSel(null); setFit(null); setOverlay(null); void load() }, [load])

  const sc = () => {
    const i = img.current
    return i && i.width ? i.naturalWidth / i.width : 1
  }
  const pos = (ev: { clientX: number; clientY: number }) => {
    const r = img.current!.getBoundingClientRect()
    const k = sc()
    return { u: (ev.clientX - r.left) * k, v: (ev.clientY - r.top) * k }
  }

  const nextUnplaced = (v: CalibView, from: string) => {
    const i = v.key_points.indexOf(from)
    const placed = (n: string) => v.points.some((p) => p.name === n)
    return v.key_points.slice(i + 1).find((n) => !placed(n))
  }

  const run = async (fn: (alive: () => boolean) => Promise<void>) => {
    const g = gen.current
    const alive = () => g === gen.current
    setBusy(true)
    try { await fn(alive); if (alive()) setErr(null) } catch (e) { if (alive()) fail(e) } finally { setBusy(false) }
  }

  const onImgClick = (ev: React.MouseEvent) => {
    if (off || !view?.has_still) return
    if (!sel) { setErr('select a point or line name first'); return }
    const { u, v } = pos(ev)
    const s = sel
    void run(async (alive) => {
      const nv = await api.calibClick(cam, { kind: s.kind, name: s.name, u, v, frame: view.frame })
      if (!alive()) return
      applyView(nv)
      if (s.kind === 'point') {
        const nx = nextUnplaced(nv, s.name)
        if (nx) setSel({ kind: 'point', name: nx })
      }
    })
  }

  const del = (kind: string, name: string, index?: number) =>
    run(async (alive) => {
      const nv = await api.calibDelete(cam, { kind, name, index: index ?? null })
      if (alive()) applyView(nv)
    })

  const onContext = (ev: React.MouseEvent) => {
    ev.preventDefault()
    if (off || !view) return
    const p = pos(ev)
    let best: { kind: string; name: string; index?: number } | null = null
    let bd = 14 * sc()
    for (const q of view.points) {
      const d = Math.hypot(q.u - p.u, q.v - p.v)
      if (d < bd) { bd = d; best = { kind: 'point', name: q.name } }
    }
    view.lines.forEach((q, i) => {
      const d = Math.hypot(q.u - p.u, q.v - p.v)
      if (d < bd) { bd = d; best = { kind: 'line', name: q.line, index: i } }
    })
    if (best) void del(best.kind, best.name, best.index)
  }

  const onMove = (ev: React.MouseEvent) => {
    const c = loupe.current, i = img.current
    setLoupeOn(true)
    const g = c?.getContext?.('2d')
    if (!c || !i || !g) return
    const p = pos(ev)
    g.imageSmoothingEnabled = false
    g.clearRect(0, 0, LOUPE_PX, LOUPE_PX)
    g.drawImage(i, p.u - LOUPE_R, p.v - LOUPE_R, 2 * LOUPE_R, 2 * LOUPE_R, 0, 0, LOUPE_PX, LOUPE_PX)
    g.strokeStyle = '#f0f'; g.lineWidth = 1
    g.beginPath(); g.moveTo(120, 0); g.lineTo(120, 240); g.moveTo(0, 120); g.lineTo(240, 120); g.stroke()
  }

  const skip = () => {
    if (!view || !sel) return
    const names = sel.kind === 'point' ? view.key_points : Object.keys(view.line_geom)
    const i = names.indexOf(sel.name)
    const nx = sel.kind === 'point' ? (nextUnplaced(view, sel.name) ?? names[i + 1]) : names[i + 1]
    if (nx) setSel({ kind: sel.kind, name: nx })
  }

  const undo = () => {
    if (sel) void del(sel.kind, sel.name)
  }

  const canUndo = !!view && !!sel &&
    (sel.kind === 'point' ? view.points.some((p) => p.name === sel.name) : view.lines.some((l) => l.line === sel.name))

  const takePicture = () => {
    if (!view) return
    if (view.points.length + view.lines.length &&
        !window.confirm("A new picture discards this camera's clicks. Continue?")) return
    void run(async (alive) => {
      const v = await api.calibStill(cam)
      if (alive()) applyView(v)
    })
  }

  const doFit = () =>
    run(async (alive) => {
      const c = await api.calibFit(cam)
      onFit?.()
      if (!alive()) return
      setFit(c)
      setOverlay(++bust.current)
    })

  const k = scale
  const mark = (o: { u: number; v: number }, label: string, col: string, key: string) => (
    <g key={key} stroke={col} fill={col} data-testid="marker" data-label={label}>
      <circle cx={o.u} cy={o.v} r={7 * k} fill="none" strokeWidth={2} vectorEffect="non-scaling-stroke" />
      <path d={`M${o.u - 11 * k} ${o.v}H${o.u + 11 * k}M${o.u} ${o.v - 11 * k}V${o.v + 11 * k}`} strokeWidth={2} vectorEffect="non-scaling-stroke" />
      <text x={o.u + 9 * k} y={o.v - 9 * k} fontSize={12 * k} stroke="none">{label}</text>
    </g>
  )

  return (
    <section className="panel calibrate">
      <div className="calib-top">
        <label>Camera{' '}
          <select value={camSel ?? ''} disabled={off || camList.length === 0} onChange={(e) => setCam(Number(e.target.value))}>
            {camList.map((c) => (
              <option key={c.id} value={c.id}>
                {positionName(c.position)}: {liveCalibration(c).label}
              </option>
            ))}
          </select>
        </label>
        <button disabled={off || !view || !streaming} onClick={takePicture}>{view?.has_still ? 'Take new picture' : 'Take picture'}</button>
        <button disabled={off || !view?.has_still} onClick={() => void doFit()}>Fit</button>
        <button disabled={off || !canUndo} onClick={undo}>Undo</button>
        <button disabled={off || !sel} onClick={skip}>Skip</button>
        {running && <span className="error">Locked while live calling runs</span>}
      </div>
      <p className="cam-meta">{view && !view.has_still ? 'Aim the camera so the court lines are visible, then take a picture. ' : ''}Select a name, then click the picture to place it. Points: re-click moves it; lines: click several times along the line. Right-click a marker to delete it.</p>
      {err && <p className="error" role="alert">{err}</p>}
      {fit && (
        <p className={fit.rms_px <= GOOD_PX ? 'ok' : 'error'}>{accuracyLabel(fit.rms_px)}. Lines should sit within {GOOD_PX} px. Flags: {fit.flags.join(', ') || 'none'}  (k1={fit.k1.toFixed(3)} k2={fit.k2.toFixed(3)})</p>
      )}
      {!view ? <p>Loading...</p> : (
        <div className="calib-main">
          <div className="calib-left">
            <div className="calib-lists">
              <h4>Points ({view.points.length})</h4>
              {view.key_points.map((n) => {
                const done = view.points.some((p) => p.name === n)
                return (
                  <div key={n} className={`item${done ? ' done' : ''}${sel?.kind === 'point' && sel.name === n ? ' sel' : ''}`}
                       onClick={() => setSel({ kind: 'point', name: n })}>
                    <span>{n}</span>
                    {done && <button className="x" aria-label={`delete ${n}`} disabled={off}
                                     onClick={(e) => { e.stopPropagation(); void del('point', n) }}>x</button>}
                  </div>
                )
              })}
              <h4>Lines ({view.lines.length} clicks)</h4>
              {Object.keys(view.line_geom).map((n) => {
                const c = view.lines.filter((l) => l.line === n).length
                return (
                  <div key={n} className={`item${c ? ' done' : ''}${sel?.kind === 'line' && sel.name === n ? ' sel' : ''}`}
                       onClick={() => setSel({ kind: 'line', name: n })}>
                    <span>{n}</span><span>{c || ''}</span>
                  </div>
                )
              })}
            </div>
            <Diagram view={view} sel={sel} />
          </div>
          <div>
            {!view.has_still ? (
              <div className="calib-imgbox">
                {preview ? <img alt="live view" src={preview} /> : <p className="cam-body">{running ? 'No picture yet' : streamText(streams[cam])}</p>}
              </div>
            ) : (
            <div className="calib-imgbox" onClick={onImgClick} onContextMenu={onContext} onMouseMove={onMove}
                 onMouseLeave={() => setLoupeOn(false)}>
              <img ref={img} alt="calibration frame" src={api.calibrationStillUrl(cam, view.frame)}
                   onLoad={(e) => {
                     const i = e.currentTarget
                     setNatural([i.naturalWidth, i.naturalHeight])
                     setScale(i.width ? i.naturalWidth / i.width : 1)
                   }} />
              {natural[0] > 0 && (
                <svg className="calib-marks" viewBox={`0 0 ${natural[0]} ${natural[1]}`}>
                  {view.points.map((p) => mark(p, p.name, '#f44', `p-${p.name}`))}
                  {view.lines.map((l, i) => mark(l, l.line, '#4cf', `l-${i}`))}
                </svg>
              )}
            </div>
            )}
            {overlay !== null && (
              <img className="calib-fit" alt="fit overlay" src={api.calibrationOverlayUrl(cam, overlay)} />
            )}
          </div>
        </div>
      )}
      <canvas ref={loupe} className="calib-loupe" width={LOUPE_PX} height={LOUPE_PX} style={{ display: loupeOn ? 'block' : 'none' }} />
    </section>
  )
}
