import type {
  CalibFit, CalibView, CameraState, CameraTile, CurrentRun, DiscoveredCamera, Recording, RunDetail, RunRow, RunState, Settings, Source, Take,
} from './types'

function detailText(detail: unknown): string {
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    return detail
      .map((d) => {
        if (d && typeof d === 'object' && 'msg' in d) {
          const loc = Array.isArray((d as { loc?: unknown[] }).loc) ? (d as { loc: unknown[] }).loc.join('.') + ': ' : ''
          return loc + String((d as { msg: unknown }).msg)
        }
        return typeof d === 'string' ? d : JSON.stringify(d)
      })
      .join('; ')
  }
  return detail == null ? '' : JSON.stringify(detail)
}

export class ApiError extends Error {
  status: number
  detail: unknown
  constructor(status: number, detail: unknown) {
    super(detailText(detail) || `HTTP ${status}`)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(path, {
    method,
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  if (!res.ok) {
    let detail: unknown = res.statusText
    try {
      const j = await res.json()
      detail = j && typeof j === 'object' && 'detail' in j ? (j as { detail: unknown }).detail : j
    } catch { /* non-JSON error body */ }
    throw new ApiError(res.status, detail)
  }
  return (await res.json()) as T
}

const q = (params: Record<string, string | number | undefined>) => {
  const s = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) if (v !== undefined) s.set(k, String(v))
  const str = s.toString()
  return str ? `?${str}` : ''
}

// URLs for <img src>
export const cameraFrameUrl = (cam: number, take?: string, n = 0, overlay = false) =>
  `/api/cameras/${cam}/frame${q({ take, n, overlay: overlay ? 1 : 0 })}`
export const callStillUrl = (runId: number, event: number) => `/api/runs/${runId}/calls/${event}/still`
export const calibrationOverlayUrl = (cam: number, bust?: number) => `/api/calibration/${cam}/overlay${q({ t: bust })}`
export const calibrationStillUrl = (cam: number, bust?: number) => `/api/calibration/${cam}/still${q({ t: bust })}`

export const takes = () => request<Take[]>('GET', '/api/takes')
export const deleteTake = (id: string) => request<{ deleted: string }>('DELETE', `/api/takes/${id}`)
export const prepareTake = (id: string) => request<{ preparing: string }>('POST', `/api/takes/${id}/prepare`)
export const settings = () => request<Settings>('GET', '/api/settings')
export const putSettings = (body: { take?: string | null; mode?: string }) => request<Settings>('PUT', '/api/settings', body)

export const startRun = (source: Source) => request<{ run_id: number }>('POST', '/api/runs', { source })
export const startLive = (half: 'near' | 'far', mode: 'singles' | 'doubles') =>
  request<{ run_id: number }>('POST', '/api/live', { half, mode })
export const recording = () => request<Recording>('GET', '/api/recording')
export const startRecording = (mode: 'singles' | 'doubles') => request<Recording>('POST', '/api/recording', { mode })
export const stopRecording = () => request<Recording>('POST', '/api/recording/stop')

export const stopRun = () => request<RunState>('POST', '/api/runs/current/stop')
export const currentRun = () => request<CurrentRun>('GET', '/api/runs/current')
export const runs = () => request<RunRow[]>('GET', '/api/runs')
export const run = (id: number) => request<RunDetail>('GET', `/api/runs/${id}`)

export const cameras = (take?: string) => request<CameraTile[]>('GET', `/api/cameras${q({ take })}`)
export const discover = () => request<DiscoveredCamera[]>('POST', '/api/cameras/discover')

/** Keeps the idle camera streams going; ask again every few seconds. */
export const watchCameras = () => request<CameraState[]>('POST', '/api/cameras/watch')

export const calibration = (cam: number) => request<CalibView>('GET', `/api/calibration/${cam}`)
export const calibStill = (cam: number) => request<CalibView>('POST', `/api/calibration/${cam}/still`)
export const calibClick = (cam: number, body: { kind: string; name: string; u: number; v: number; frame: number }) =>
  request<CalibView>('POST', `/api/calibration/${cam}/click`, body)
export const calibDelete = (cam: number, body: { kind: string; name: string; index?: number | null }) =>
  request<CalibView>('POST', `/api/calibration/${cam}/delete`, body)
export const calibFit = (cam: number) => request<CalibFit>('POST', `/api/calibration/${cam}/fit`)
