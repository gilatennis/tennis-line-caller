import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { announce, loadSoundMode, saveSoundMode } from './speech'

const speak = vi.fn()
const played: string[] = []
let playResult: () => Promise<void> = () => Promise.resolve()
class FakeAudio { src: string; constructor(src: string) { this.src = src; played.push(src) } play() { return playResult() } }

beforeEach(() => {
  speak.mockClear()
  played.length = 0
  playResult = () => Promise.resolve()
  localStorage.clear()
  Object.assign(window, { speechSynthesis: { speak }, Audio: FakeAudio })
  Object.assign(window, { SpeechSynthesisUtterance: class { text: string; constructor(t: string) { this.text = t } } })
})
afterEach(() => { delete (window as unknown as Record<string, unknown>).speechSynthesis })
const spoken = () => speak.mock.calls.map((c) => (c[0] as { text: string }).text)

describe('announce', () => {
  it('speaks the word in speech mode', () => {
    announce('OUT', 'speech')
    announce('IN', 'speech')
    expect(spoken()).toEqual(['Out', 'In'])
    expect(played).toEqual([])
  })

  it('plays the matching clip in clips mode', async () => {
    announce('OUT', 'clips')
    announce('IN', 'clips')
    await Promise.resolve()
    expect(played).toEqual(['/sounds/out.mp3', '/sounds/in.mp3'])
    expect(speak).not.toHaveBeenCalled()
  })

  it('falls back to speech when a clip cannot play', async () => {
    playResult = () => Promise.reject(new Error('NotSupportedError'))
    announce('OUT', 'clips')
    await vi.waitFor(() => expect(spoken()).toEqual(['Out']))
  })
})

describe('sound mode preference', () => {
  it('defaults to speech', () => { expect(loadSoundMode()).toBe('speech') })

  it('remembers the choice in this browser', () => {
    saveSoundMode('clips')
    expect(loadSoundMode()).toBe('clips')
  })

  it('ignores an unknown stored value', () => {
    localStorage.setItem('lineapp.sound', 'kazoo')
    expect(loadSoundMode()).toBe('speech')
  })
})
