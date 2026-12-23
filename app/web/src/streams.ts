import { useEffect, useState } from 'react'
import * as api from './api'
import type { Streams } from './types'

export const WATCH_MS = 2000

/** The idle camera streams' states. While `watching` and the page is visible the server is asked again and
 * again, which also keeps the streams going; they stop by themselves soon after. */
export function useStreams(watching: boolean): Streams {
  const [streams, setStreams] = useState<Streams>({})
  useEffect(() => {
    if (!watching) return
    let live = true
    let timer: ReturnType<typeof setTimeout> | undefined
    const ask = () => {
      const next = () => { if (live) timer = setTimeout(ask, WATCH_MS) }
      if (document.hidden) return next()
      api.watchCameras().then((l) => {
        if (live) setStreams(Object.fromEntries(l.map((c) => [c.id, c.state])))
      }, () => {}).then(next)
    }
    ask()
    return () => { live = false; clearTimeout(timer); setStreams({}) }
  }, [watching])
  return streams
}

export function streamText(state: Streams[number] | undefined): string {
  if (state === 'missing') return 'Camera not detected'
  if (state === 'busy') return 'In use by the recording program'
  return 'Connecting…'
}
