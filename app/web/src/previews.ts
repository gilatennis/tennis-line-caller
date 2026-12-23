import { useEffect, useState } from 'react'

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
export function usePreviewUrl(store: PreviewStore, cam: number, active: boolean): string | null {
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
