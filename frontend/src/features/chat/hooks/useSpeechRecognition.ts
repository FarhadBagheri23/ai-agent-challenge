import { useCallback, useEffect, useRef, useState } from 'react'

/** Dictation, from the browser.
 *
 * ponytail: the Web Speech API, not a transcription service. It costs no
 * tokens, adds no dependency, needs no backend route and no audio ever leaves
 * the device for *us* - the browser handles it. A Whisper endpoint would be a
 * new route, a new upload path, a new rate limit and a per-minute bill, to fill
 * in the same text box.
 *
 * Ceiling: Chrome, Edge and Safari only - Firefox does not implement it. So
 * `supported` is false there and the caller hides the button rather than
 * offering something that will not work.
 */

/** The slice of the API this uses. The DOM lib does not declare it, and the
 *  alternative to eight lines here is `any`, which the project forbids. */
interface SpeechRecognitionAlternative {
  transcript: string
}
interface SpeechRecognitionResult {
  0: SpeechRecognitionAlternative
  isFinal: boolean
  length: number
}
interface SpeechRecognitionEvent {
  resultIndex: number
  results: { length: number; [index: number]: SpeechRecognitionResult }
}
interface SpeechRecognitionLike {
  lang: string
  continuous: boolean
  interimResults: boolean
  start: () => void
  stop: () => void
  abort: () => void
  onresult: ((event: SpeechRecognitionEvent) => void) | null
  onerror: (() => void) | null
  onend: (() => void) | null
}
type SpeechRecognitionConstructor = new () => SpeechRecognitionLike

function constructor(): SpeechRecognitionConstructor | undefined {
  const scope = window as unknown as {
    SpeechRecognition?: SpeechRecognitionConstructor
    webkitSpeechRecognition?: SpeechRecognitionConstructor
  }
  return scope.SpeechRecognition ?? scope.webkitSpeechRecognition
}

export const speechSupported = constructor() !== undefined

/**
 * @param language BCP-47 tag. Persian dictation needs `fa-IR` explicitly -
 *   left unset the engine assumes the browser's UI language and transcribes
 *   Persian speech as nonsense Latin.
 * @param onTranscript called with the settled text of each utterance.
 */
export function useSpeechRecognition(language: string, onTranscript: (text: string) => void) {
  const [listening, setListening] = useState(false)
  const recognition = useRef<SpeechRecognitionLike | null>(null)
  // Held in a ref so restarting is not required every time the caller
  // re-renders with a new closure.
  const latest = useRef(onTranscript)
  latest.current = onTranscript

  useEffect(() => {
    const Recognition = constructor()
    if (!Recognition) return

    const instance = new Recognition()
    instance.lang = language
    // One utterance per press. `continuous` would leave the microphone open
    // until something else closed it, which is not a thing to do quietly.
    instance.continuous = false
    instance.interimResults = false
    instance.onresult = (event) => {
      let text = ''
      for (let index = event.resultIndex; index < event.results.length; index += 1) {
        if (event.results[index].isFinal) text += event.results[index][0].transcript
      }
      if (text) latest.current(text)
    }
    // Both paths clear the flag. A permission denial or a silent room ends the
    // session without a result, and a mic button stuck on "listening" reads as
    // a hang - or worse, as still recording.
    instance.onerror = () => setListening(false)
    instance.onend = () => setListening(false)
    recognition.current = instance

    return () => {
      instance.onresult = null
      instance.onerror = null
      instance.onend = null
      instance.abort()
      recognition.current = null
    }
  }, [language])

  const toggle = useCallback(() => {
    const instance = recognition.current
    if (!instance) return
    if (listening) {
      instance.stop()
      setListening(false)
      return
    }
    try {
      instance.start()
      setListening(true)
    } catch {
      // start() throws if it is already running - which means it is already
      // doing what was asked.
      setListening(true)
    }
  }, [listening])

  return { supported: speechSupported, listening, toggle }
}
