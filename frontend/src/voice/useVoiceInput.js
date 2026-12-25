import { useCallback, useEffect, useRef, useState } from 'react'
import { IDLE, VOICE_LANGS, createVoiceSession, loadVoiceLang, recognitionClass, saveVoiceLang } from './speech.js'

const browser = typeof window === 'undefined' ? null : window
const storage = () => {
  try {
    return browser?.sessionStorage ?? null
  } catch {
    return null
  }
}

/**
 * Dictation into the message box. `onText(text)` receives each final piece of speech;
 * the caller adds it to the box. Nothing is ever sent from here. Listening stops on
 * stop(), when the page is hidden and on unmount.
 */
export default function useVoiceInput({ onText }) {
  const Recognition = recognitionClass(browser)
  const [lang, setLangState] = useState(() => loadVoiceLang(storage()))
  const [state, setState] = useState(IDLE)
  const session = useRef(null)
  const latestOnText = useRef(onText)

  useEffect(() => {
    latestOnText.current = onText
  }, [onText])

  const stop = useCallback(() => session.current?.stop(), [])

  const start = useCallback(() => {
    if (!Recognition || session.current?.active) return
    session.current = createVoiceSession({
      Recognition,
      lang,
      onText: (text) => latestOnText.current?.(text),
      onState: setState,
    })
    session.current.start()
  }, [Recognition, lang])

  const toggle = useCallback(() => (session.current?.active ? stop() : start()), [start, stop])

  const setLang = useCallback((next) => {
    if (!VOICE_LANGS.some((item) => item.value === next)) return
    // A new language applies from the next press of the microphone.
    session.current?.stop()
    saveVoiceLang(storage(), next)
    setLangState(next)
  }, [])

  const dismiss = useCallback(() => setState((current) => (current.status === 'error' ? IDLE : current)), [])

  // Stop when the tab is hidden, and drop the session when the composer goes away.
  useEffect(() => {
    const onVisibility = () => {
      if (document.visibilityState === 'hidden') session.current?.stop()
    }
    document.addEventListener('visibilitychange', onVisibility)
    return () => {
      document.removeEventListener('visibilitychange', onVisibility)
      session.current?.abort()
      session.current = null
    }
  }, [])

  return {
    supported: Boolean(Recognition),
    lang,
    setLang,
    state,
    listening: state.status === 'listening' || state.status === 'starting',
    toggle,
    stop,
    dismiss,
  }
}
