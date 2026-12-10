import { afterEach, describe, expect, it } from 'vitest'
import { createVoice, type Voice } from './voice'

/** A fake browser tab: its own visibility, sharing one BroadcastChannel name with the other fake tabs. */
function tab(name: string, visible = true) {
  let shown = visible
  let onShow: (() => void) | null = null
  const v = createVoice({
    channelName: name,
    visible: () => shown,
    onShow: (fn) => { onShow = fn; return () => { onShow = null } },
    settleMs: 20,
  })
  return {
    v,
    show() { shown = true; onShow?.() },
    hide() { shown = false },
  }
}

const tick = (ms = 60) => new Promise((r) => setTimeout(r, ms))
let open: Voice[] = []
const track = <T extends { v: Voice }>(t: T) => { open.push(t.v); return t }
afterEach(() => { open.forEach((v) => v.close()); open = [] })

describe('one voice per browser', () => {
  it('a lone tab speaks', async () => {
    const a = track(tab('c1'))
    await tick()
    expect(a.v.isSpeaker()).toBe(true)
  })

  it('a newly opened visible tab takes the voice from the older one', async () => {
    const a = track(tab('c2'))
    await tick()
    const b = track(tab('c2'))
    await tick()
    expect([a.v.isSpeaker(), b.v.isSpeaker()]).toEqual([false, true])
  })

  it('a tab opened in the background does not take the voice', async () => {
    const a = track(tab('c3'))
    await tick()
    const b = track(tab('c3', false))
    await tick()
    expect([a.v.isSpeaker(), b.v.isSpeaker()]).toEqual([true, false])
  })

  it('showing a tab gives it the voice', async () => {
    const a = track(tab('c4'))
    await tick()
    const b = track(tab('c4'))
    await tick()
    b.hide()
    a.show()
    await tick()
    expect([a.v.isSpeaker(), b.v.isSpeaker()]).toEqual([true, false])
  })

  it('when the speaking tab closes, exactly one of the others takes over', async () => {
    const a = track(tab('c5', false))
    await tick()
    const b = track(tab('c5', false))
    const c = track(tab('c5'))
    await tick()
    expect(c.v.isSpeaker()).toBe(true)
    c.v.close()
    open = open.filter((v) => v !== c.v)
    await tick(120)
    expect([a.v.isSpeaker(), b.v.isSpeaker()].filter(Boolean)).toHaveLength(1)
  })

  it('a background tab with no other tab open speaks after the settle time', async () => {
    const a = track(tab('c6', false))
    expect(a.v.isSpeaker()).toBe(false)
    await tick()
    expect(a.v.isSpeaker()).toBe(true)
  })
})
