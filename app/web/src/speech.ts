/** How calls are announced: the browser's speech synthesis, or the local sound clips in public/sounds/. */
export type SoundMode = 'speech' | 'clips'

const KEY = 'lineapp.sound' // per browser: the clips are local files, so one device may have them and another not

/** Speak `text` with the browser's speech synthesis; a no-op where it is unavailable. */
export function speak(text: string) {
  const synth = window.speechSynthesis
  if (!synth || typeof SpeechSynthesisUtterance === 'undefined') return
  synth.speak(new SpeechSynthesisUtterance(text))
}

/** Announce a call. In clips mode play /sounds/in.mp3 or /sounds/out.mp3; if the clip is missing or
 *  cannot play (the server answers a missing file with the app page), speak the word instead. */
export function announce(call: 'IN' | 'OUT', mode: SoundMode) {
  const word = call === 'OUT' ? 'Out' : 'In'
  if (mode === 'clips' && typeof Audio !== 'undefined') {
    const audio = new Audio(`/sounds/${call === 'OUT' ? 'out' : 'in'}.mp3`)
    audio.play().catch(() => speak(word))
    return
  }
  speak(word)
}

export function loadSoundMode(): SoundMode {
  try {
    return localStorage.getItem(KEY) === 'clips' ? 'clips' : 'speech'
  } catch {
    return 'speech'
  }
}

export function saveSoundMode(mode: SoundMode) {
  try { localStorage.setItem(KEY, mode) } catch { /* private mode: the choice lasts this session only */ }
}
