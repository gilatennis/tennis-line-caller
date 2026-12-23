import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { connect, mergeCalls } from './ws'
import type { Call, WsMessage } from './types'
import * as api from './api'

class FakeWS {
  static last: FakeWS
  static all: FakeWS[] = []
  binaryType = 'blob'
  onopen: (() => void) | null = null
  onmessage: ((e: { data: unknown }) => void) | null = null
  onclose: (() => void) | null = null
  closed = false
  url: string
  constructor(url: string) { this.url = url; FakeWS.last = this; FakeWS.all.push(this) }
  close() { this.closed = true }
}

const call = (run_id: number, event: number, extra: Partial<Call> = {}): Call => ({
  run_id, event, rally: 1, t_s: 1, half: 'near', call: 'IN', signed_distance: 0.1, x: 1, z: 2,
  cams: [0], flags: [], rejected: '', delay_s: 0.2, ...extra,
})

describe('ws', () => {
  beforeEach(() => {
    FakeWS.all = []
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

describe('ws settings', () => {
  it('fetches the settings again on every connect: a restarted server has closed the take', async () => {
    vi.stubGlobal('WebSocket', FakeWS)
    vi.spyOn(api, 'currentRun').mockRejectedValue(new Error('x'))
    vi.spyOn(api, 'recording').mockRejectedValue(new Error('x'))
    vi.spyOn(api, 'settings').mockResolvedValue({ take: null, mode: 'singles', take_mode: null })
    const msgs: WsMessage[] = []
    const stop = connect((m) => msgs.push(m), () => {})
    FakeWS.last.onopen!()
    await vi.waitFor(() => expect(msgs).toContainEqual({ type: 'settings', take: null, mode: 'singles', take_mode: null }))
    stop()
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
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

describe('ws reconnect and refill', () => {
  const idleState = { state: 'idle' as const, run_id: 1, take: null, mode: null, source: null, frame: 0, n_frames: 0, fps: null, error: null, status: 'done' as const }
  beforeEach(() => {
    vi.useFakeTimers()
    FakeWS.all = []
    vi.stubGlobal('WebSocket', FakeWS)
    vi.spyOn(api, 'currentRun').mockResolvedValue({ state: idleState, calls: [call(1, 0), call(1, 1)] })
  })
  afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); vi.restoreAllMocks() })

  it('reconnects with doubling backoff capped at 5 s, reset after open', () => {
    connect(() => {}, () => {})
    const delays = [500, 1000, 2000, 4000, 5000, 5000]
    delays.forEach((d, i) => {
      expect(FakeWS.all).toHaveLength(i + 1)
      FakeWS.last.onclose!()
      vi.advanceTimersByTime(d - 1)
      expect(FakeWS.all).toHaveLength(i + 1)
      vi.advanceTimersByTime(1)
      expect(FakeWS.all).toHaveLength(i + 2)
    })
    FakeWS.last.onopen!()
    const n = FakeWS.all.length
    FakeWS.last.onclose!()
    vi.advanceTimersByTime(499)
    expect(FakeWS.all).toHaveLength(n)
    vi.advanceTimersByTime(1)
    expect(FakeWS.all).toHaveLength(n + 1)
  })

  it('disconnect cancels a pending reconnect', () => {
    const stop = connect(() => {}, () => {})
    FakeWS.last.onclose!()
    stop()
    vi.advanceTimersByTime(10000)
    expect(FakeWS.all).toHaveLength(1)
  })

  it('keeps one live socket after a close', () => {
    connect(() => {}, () => {})
    const first = FakeWS.last
    first.onclose!()
    first.onclose!() // a duplicate close event must not schedule a second socket
    vi.advanceTimersByTime(60000)
    expect(FakeWS.all.filter((w) => w !== first)).toHaveLength(1)
  })

  it('refill replays run_state then calls', async () => {
    const msgs: WsMessage[] = []
    connect((m) => msgs.push(m), () => {})
    FakeWS.last.onopen!()
    await vi.advanceTimersByTimeAsync(0)
    expect(msgs.map((m) => m.type)).toEqual(['run_state', 'call', 'call'])
  })

  it('retries the refill while the socket is still current', async () => {
    const msgs: WsMessage[] = []
    vi.spyOn(api, 'currentRun')
      .mockRejectedValueOnce(new Error('boom'))
      .mockResolvedValue({ state: idleState, calls: [call(1, 0)] })
    connect((m) => msgs.push(m), () => {})
    FakeWS.last.onopen!()
    await vi.advanceTimersByTimeAsync(0)
    expect(msgs).toHaveLength(0)
    await vi.advanceTimersByTimeAsync(5000)
    expect(msgs.map((m) => m.type)).toEqual(['run_state', 'call'])
  })
})
