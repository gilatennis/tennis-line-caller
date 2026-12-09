/** Speak `text` with the browser's speech synthesis; a no-op where it is unavailable. */
export function speak(text: string) {
  const synth = window.speechSynthesis
  if (!synth || typeof SpeechSynthesisUtterance === 'undefined') return
  synth.speak(new SpeechSynthesisUtterance(text))
}
