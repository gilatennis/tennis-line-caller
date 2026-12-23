import * as api from './api'
import type { Call, WsMessage } from './types'

/** Keep one call per (run_id, event); a later copy replaces the earlier one. Sorted by run, then event. */
export function mergeCalls(existing: Call[], incoming: Call[]): Call[] {
  const byKey = new Map<string, Call>()
  for (const c of [...existing, ...incoming]) byKey.set(`${c.run_id}:${c.event}`, c)
  return [...byKey.values()].sort((a, b) => a.run_id - b.run_id || a.event - b.event)
}

export function parsePreview(buf: ArrayBuffer): { cam: number; jpeg: Blob } {
  const cam = new Uint8Array(buf, 0, 1)[0]
  return { cam, jpeg: new Blob([buf.slice(1)], { type: 'image/jpeg' }) }
}

/**
 * Open /ws and keep it open (backoff 0.5 s doubling to 5 s). After each (re)connect the current run is
 * fetched and replayed as run_state + call messages (call messages flagged replay = true) so calls missed while disconnected are filled in.
 * Returns a function that closes the connection for good.
 */
export function connect(
  onMessage: (m: WsMessage, replay?: boolean) => void,
  onPreview: (cam: number, jpeg: Blob) => void,
): () => void {
  let sock: WebSocket | null = null
  let stopped = false
  let delay = 500
  let timer: ReturnType<typeof setTimeout> | undefined

  const open = () => {
    if (stopped) return
    const proto = location.protocol === 'https:' ? 'wss' : 'ws'
    const ws = new WebSocket(`${proto}://${location.host}/ws`)
    sock = ws
    ws.binaryType = 'arraybuffer'
    ws.onopen = () => {
      delay = 500
      let retry = 500
      const refill = () => {
        api.currentRun().then(
          (cur) => {
            if (stopped || sock !== ws) return
            onMessage({ type: 'run_state', ...cur.state })
            for (const c of cur.calls) onMessage({ type: 'call', ...c }, true)
          },
          () => {
            // the socket stays open, so no reconnect would refill: retry while it is still current
            if (stopped || sock !== ws) return
            setTimeout(refill, retry)
            retry = Math.min(retry * 2, 5000)
          },
        )
      }
      refill()
      // a restarted server has closed the take this page may still show
      api.settings().then(
        (s) => { if (!stopped && sock === ws) onMessage({ type: 'settings', ...s }) },
        () => {},
      )
      api.recording().then(
        (r) => { if (!stopped && sock === ws) onMessage({ type: 'recording', ...r }) },
        () => {}, // while recording, the next message comes within a second
      )
    }
    ws.onmessage = (e) => {
      if (typeof e.data === 'string') {
        try { onMessage(JSON.parse(e.data) as WsMessage) } catch { /* ignore malformed frame */ }
      } else if (e.data instanceof ArrayBuffer && e.data.byteLength > 1) {
        const { cam, jpeg } = parsePreview(e.data)
        onPreview(cam, jpeg)
      }
    }
    ws.onclose = () => {
      if (stopped || sock !== ws) return
      sock = null
      timer = setTimeout(open, delay)
      delay = Math.min(delay * 2, 5000)
    }
  }
  open()

  return () => {
    stopped = true
    if (timer) clearTimeout(timer)
    sock?.close()
  }
}
