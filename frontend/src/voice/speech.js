// Voice input and read-aloud with the browser's own Web Speech API. Pure: no React.
// The browser and its speech service come in as arguments, so all of this runs in
// Node with fakes. Voice only ever fills the message box: nothing here sends,
// confirms or declines anything.

export const VOICE_LANGS = [
  { value: 'en-IN', label: 'English (India)' },
  { value: 'hi-IN', label: 'Hindi' },
]
const DEFAULT_LANG = 'en-IN'
const LANG_KEY = 'twiggy-genie.voice-lang'
export const MAX_MESSAGE = 2000

/** SpeechRecognition, with the webkit prefix Chrome and Edge use, or null when unsupported. */
export function recognitionClass(win) {
  return win?.SpeechRecognition ?? win?.webkitSpeechRecognition ?? null
}

/** True when the browser can read text aloud. */
export function canReadAloud(win) {
  return Boolean(win?.speechSynthesis && win?.SpeechSynthesisUtterance)
}

/** The voice language chosen in this tab (sessionStorage), or English (India). */
export function loadVoiceLang(storage) {
  try {
    const saved = storage?.getItem(LANG_KEY)
    return VOICE_LANGS.some((item) => item.value === saved) ? saved : DEFAULT_LANG
  } catch {
    return DEFAULT_LANG
  }
}

export function saveVoiceLang(storage, lang) {
  if (!VOICE_LANGS.some((item) => item.value === lang)) return
  try {
    storage?.setItem(LANG_KEY, lang)
  } catch {
    // Storage can be unavailable (private mode); the choice then lasts for this page only.
  }
}

const ERRORS = {
  'not-allowed': "Microphone access is blocked. Allow it in your browser's site settings to use voice, or type instead.",
  'service-not-allowed': "Microphone access is blocked. Allow it in your browser's site settings to use voice, or type instead.",
  'no-speech': 'No speech was heard. Press the microphone and try again.',
  'audio-capture': 'No microphone was found. Check that one is connected, or type instead.',
  network: "The browser's speech service couldn't be reached. Check your connection, or type instead.",
  'language-not-supported': "This browser can't recognise speech in the chosen language. Try the other language, or type.",
}
export const VOICE_ERROR = 'Voice input stopped because of a problem. You can type instead.'
export const NO_SPEECH = ERRORS['no-speech']

/** Plain words for a SpeechRecognition error code; null for a stop the user asked for. */
export function voiceErrorMessage(code) {
  if (code === 'aborted') return null
  return ERRORS[code] ?? VOICE_ERROR
}

/** Add dictated text to what is already in the box, with one space between, within the length limit. */
export function appendTranscript(current, text, max = MAX_MESSAGE) {
  const words = String(text ?? '').replace(/\s+/g, ' ').trim()
  if (!words) return current
  const before = String(current ?? '')
  const joined = before && !/\s$/.test(before) ? `${before} ${words}` : `${before}${words}`
  return joined.slice(0, max)
}

/** Read Hindi script with a Hindi voice; everything else, Hinglish included, in English (India). */
export function speechLang(text) {
  return /[\u0900-\u097F]/.test(String(text ?? '')) ? 'hi-IN' : 'en-IN'
}

export const IDLE = { status: 'idle', message: null, interim: '' }

/**
 * One listening session. `onText(text)` gets each final piece of speech, to add to the
 * box; `onState(state)` gets {status: 'starting'|'listening'|'idle'|'error', message, interim}.
 * Continuous until stop(); the browser may also end it by itself.
 */
export function createVoiceSession({ Recognition, lang, onText, onState }) {
  let recognition = null
  let heard = false
  let stopping = false
  let failed = false
  let state = IDLE
  const set = (next) => {
    state = { ...state, ...next }
    onState(state)
  }

  function start() {
    if (!Recognition || recognition) return false
    heard = false
    stopping = false
    failed = false
    try {
      recognition = new Recognition()
      recognition.lang = lang
      recognition.continuous = true
      recognition.interimResults = true
      recognition.maxAlternatives = 1
      recognition.onstart = () => set({ status: 'listening', message: null, interim: '' })
      recognition.onresult = (event) => {
        let interim = ''
        const results = event?.results ?? []
        for (let index = event?.resultIndex ?? 0; index < results.length; index += 1) {
          const result = results[index]
          const text = result?.[0]?.transcript ?? ''
          if (result?.isFinal) {
            if (text.trim()) {
              heard = true
              onText(text)
            }
          } else {
            interim += text
          }
        }
        if (interim.trim()) heard = true
        set({ interim: interim.trim() })
      }
      recognition.onerror = (event) => {
        const message = voiceErrorMessage(event?.error)
        if (!message) return // aborted on purpose
        failed = true
        set({ status: 'error', message, interim: '' })
      }
      recognition.onend = () => {
        recognition = null
        if (failed) return
        // Ended by the browser before anything was heard, and not by the user: say so.
        if (!heard && !stopping) set({ status: 'error', message: NO_SPEECH, interim: '' })
        else set(IDLE)
      }
      set({ status: 'starting', message: null, interim: '' })
      recognition.start()
      return true
    } catch {
      recognition = null
      set({ status: 'error', message: VOICE_ERROR, interim: '' })
      return false
    }
  }

  /** Stop and keep what was already heard (the browser may still deliver a last result). */
  function stop() {
    if (!recognition) return
    stopping = true
    try {
      recognition.stop()
    } catch {
      recognition = null
      set(IDLE)
    }
  }

  /** Stop at once and drop anything not yet delivered (unmount). */
  function abort() {
    if (!recognition) return
    stopping = true
    const current = recognition
    recognition = null
    current.onresult = null
    current.onerror = null
    current.onend = null
    try {
      current.abort()
    } catch {
      // Already stopped.
    }
  }

  return { start, stop, abort, get active() { return recognition !== null }, get state() { return state } }
}

/**
 * Read one message aloud. Only one message is read at a time: starting another
 * stops the first. `onEnd` runs when reading finishes, fails or is stopped.
 */
export function speak(win, text, onEnd) {
  const synth = win?.speechSynthesis
  if (!synth || !win.SpeechSynthesisUtterance || !String(text ?? '').trim()) return false
  synth.cancel()
  const utterance = new win.SpeechSynthesisUtterance(String(text))
  utterance.lang = speechLang(text)
  utterance.onend = () => onEnd?.()
  utterance.onerror = () => onEnd?.()
  synth.speak(utterance)
  return true
}

export function stopSpeaking(win) {
  win?.speechSynthesis?.cancel()
}

/**
 * The read-aloud state: which message is being read (or null). Starting a message
 * cancels the one before, whose own end event then fires late: only the message
 * still current may clear the state. `onChange(readingId)` reports every change.
 */
export function createReader(win, onChange) {
  let readingId = null
  const set = (next) => {
    readingId = next
    onChange(next)
  }
  return {
    get readingId() {
      return readingId
    },
    read(id, text) {
      readingId = id
      const started = speak(win, text, () => {
        if (readingId === id) set(null)
      })
      set(started ? id : null)
      return started
    },
    stop() {
      readingId = null
      stopSpeaking(win)
      onChange(null)
    },
  }
}
