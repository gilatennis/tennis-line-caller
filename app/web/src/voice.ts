/**
 * One voice per browser: of all the app's open tabs, only one speaks the calls.
 *
 * The tabs talk over a BroadcastChannel (it works on plain http, which Web Locks do not, and the
 * app is opened over http from other machines). The rule: the tab the user last looked at speaks.
 * - A tab claims the voice when it opens visible or is shown; the others give it up.
 * - When the speaking tab closes, or a tab opens in the background, the tabs hold a short
 *   election: each announces itself, and after `settleMs` the winner (visible tabs first, then the
 *   smallest id) claims the voice, unless the speaker answered "here" in the meantime.
 * Without BroadcastChannel every tab speaks, as before.
 */
export interface Voice {
  isSpeaker(): boolean
  close(): void
}

export interface VoiceDeps {
  channelName?: string
  visible?: () => boolean
  /** Call fn whenever this tab is shown to the user; returns an unsubscribe function. */
  onShow?: (fn: () => void) => () => void
  /** Call fn when the tab is going away; returns an unsubscribe function. */
  onHide?: (fn: () => void) => () => void
  settleMs?: number
}

type Msg =
  | { t: 'claim'; id: string }
  | { t: 'alive'; id: string; visible: boolean }
  | { t: 'here'; id: string }
  | { t: 'release'; id: string }

const browserVisible = () => typeof document === 'undefined' || document.visibilityState === 'visible'

function browserOnShow(fn: () => void): () => void {
  const onVis = () => { if (browserVisible()) fn() }
  document.addEventListener('visibilitychange', onVis)
  window.addEventListener('focus', fn)
  return () => {
    document.removeEventListener('visibilitychange', onVis)
    window.removeEventListener('focus', fn)
  }
}

function browserOnHide(fn: () => void): () => void {
  window.addEventListener('pagehide', fn)
  return () => window.removeEventListener('pagehide', fn)
}

export function createVoice(deps: VoiceDeps = {}): Voice {
  if (typeof BroadcastChannel === 'undefined') return { isSpeaker: () => true, close: () => {} }
  const visible = deps.visible ?? browserVisible
  const settleMs = deps.settleMs ?? 300
  const id = `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`
  const ch = new BroadcastChannel(deps.channelName ?? 'linecaller-voice')
  let speaker = false
  let closed = false
  let election: { candidates: Map<string, boolean>; claimed: boolean; timer: ReturnType<typeof setTimeout> } | null = null

  const post = (m: Msg) => { if (!closed) ch.postMessage(m) }
  const claim = () => { speaker = true; post({ t: 'claim', id }) }

  const elect = () => {
    if (election) return
    const candidates = new Map([[id, visible()]])
    election = {
      candidates,
      claimed: false,
      timer: setTimeout(() => {
        const e = election
        election = null
        if (!e || e.claimed || closed) return
        const [winner] = [...e.candidates].sort(([a, va], [b, vb]) => Number(vb) - Number(va) || (a < b ? -1 : 1))
        if (winner[0] === id) claim()
      }, settleMs),
    }
    post({ t: 'alive', id, visible: candidates.get(id)! })
  }

  ch.onmessage = (e: MessageEvent<Msg>) => {
    const m = e.data
    if (m.t === 'claim') {
      speaker = false
      if (election) election.claimed = true
    } else if (m.t === 'alive') {
      // a speaker answers "here" (not a claim, which would take the voice from a newer claimant),
      // so an election started elsewhere ends without a new winner
      if (speaker) post({ t: 'here', id })
      else { elect(); election?.candidates.set(m.id, m.visible) }
    } else if (m.t === 'here') {
      if (election) election.claimed = true
    } else if (m.t === 'release') {
      if (!speaker) elect()
    }
  }

  const unShow = (deps.onShow ?? browserOnShow)(claim)
  const release = () => { if (speaker) { post({ t: 'release', id }); speaker = false } }
  const unHide = (deps.onHide ?? browserOnHide)(release)

  if (visible()) claim()
  else elect()

  return {
    isSpeaker: () => speaker,
    close: () => {
      if (closed) return
      release()
      closed = true
      if (election) clearTimeout(election.timer)
      unShow()
      unHide()
      ch.close()
    },
  }
}
