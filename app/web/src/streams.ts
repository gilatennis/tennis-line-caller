import { useEffect, useState } from 'react'
import * as api from './api'
import type { CameraState, Streams } from './types'

export const WATCH_MS = 2000
const NONE: CameraState[] = []

export const toStreams = (cams: CameraState[]): Streams => Object.fromEntries(cams.map((c) => [c.id, c.state]))

/** The idle camera streams' states. While `watching` and the page is visible the server is asked again and
 * again, which also keeps the streams going; they stop by themselves soon after. */
export function useStreams(watching: boolean): CameraState[] {
  const [cams, setCams] = useState<CameraState[]>(NONE)
  useEffect(() => {
    if (!watching) return
    let live = true
    let timer: ReturnType<typeof setTimeout> | undefined
    const ask = () => {
      const next = () => { if (live) timer = setTimeout(ask, WATCH_MS) }
      if (document.hidden) return next()
      api.watchCameras().then((l) => {
        if (live) setCams(l)
      }, () => {}).then(next)
    }
    ask()
    return () => { live = false; clearTimeout(timer); setCams(NONE) }
  }, [watching])
  return cams
}

export function streamText(state: Streams[number] | undefined): string {
  if (state === 'missing') return 'Camera not detected'
  if (state === 'busy') return 'In use by the recording program'
  return 'Connecting…'
}
