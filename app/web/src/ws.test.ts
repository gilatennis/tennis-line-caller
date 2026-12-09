import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { connect, mergeCalls } from './ws'
import type { Call, WsMessage } from './types'
import * as api from './api'

class FakeWS {
  static last: FakeWS
  binaryType = 'blob'
  onopen: (() => void) | null = null
  onmessage: ((e: { data: unknown }) => void) | null = null
  onclose: (() => void) | null = null
  closed = false
  url: string
  constructor(url: string) { this.url = url; FakeWS.last = this }
  close() { this.closed = true }
}

const call = (run_id: number, event: number, extra: Partial<Call> = {}): Call => ({
  run_id, event, rally: 1, t_s: 1, half: 'near', call: 'IN', signed_distance: 0.1, x: 1, z: 2,
  cams: [0], flags: [], rejected: '', delay_s: 0.2, ...extra,
})

describe('ws', () => {
  beforeEach(() => {
    vi.stubGlobal('WebSocket', FakeWS)
    vi.spyOn(api, 'currentRun').mockResolvedValue({
      state: { state: 'idle', run_id: null, take: null, mode: null, source: null, frame: 0, n_frames: 0, fps: null, error: null, status: null },
      calls: [],
    })
  })
  afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks() })

  it('parses binary preview header', async () => {
    const previews: [number, Blob][] = []
    const stop = connect(() => {}, (c, b) => previews.push([c, b]))
    const sock = FakeWS.last
    expect(sock.binaryType).toBe('arraybuffer')
    const buf = new Uint8Array([3, 0xff, 0xd8, 0xff]).buffer
    sock.onmessage!({ data: buf })
    expect(previews).toHaveLength(1)
    expect(previews[0][0]).toBe(3)
    expect(previews[0][1].size).toBe(3)
    stop()
    expect(sock.closed).toBe(true)
  })

  it('parses JSON messages and refetches the current run on open', async () => {
    const msgs: WsMessage[] = []
    const stop = connect((m) => msgs.push(m), () => {})
    const sock = FakeWS.last
    sock.onopen!()
    expect(api.currentRun).toHaveBeenCalledTimes(1)
    sock.onmessage!({ data: JSON.stringify({ type: 'progress', frame: 1, n_frames: 5 }) })
    expect(msgs).toEqual([{ type: 'progress', frame: 1, n_frames: 5 }])
    stop()
  })
})

describe('mergeCalls', () => {
  it('drops duplicates by run and event', () => {
    const a = call(1, 0), b = call(1, 1), a2 = call(1, 0, { call: 'OUT' }), c = call(2, 0)
    const merged = mergeCalls([a, b], [a2, c])
    expect(merged).toHaveLength(3)
    expect(merged.filter((x) => x.run_id === 1 && x.event === 0)).toHaveLength(1)
  })
})
