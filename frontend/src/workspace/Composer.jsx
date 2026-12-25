import { forwardRef, useCallback, useId } from 'react'
import { MAX_MESSAGE, VOICE_LANGS, appendTranscript } from '../voice/speech.js'
import useVoiceInput from '../voice/useVoiceInput.js'

function MicIcon({ className }) {
  return (
    <svg viewBox="0 0 20 20" className={className} fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
      <rect x="7" y="2.5" width="6" height="10" rx="3" />
      <path d="M4.5 9.5a5.5 5.5 0 0 0 11 0M10 15v2.5" strokeLinecap="round" />
    </svg>
  )
}

/**
 * The message box. Enter sends, Shift+Enter adds a line. Without `onSend` the
 * send button stays disabled and `note` explains why.
 *
 * Voice (only where the browser supports speech recognition) puts what was said
 * into the box to read and edit. It never sends, and so never confirms anything:
 * sending is always the user's own press of Send or Enter. `onChange` must accept
 * an updater function, as a state setter does.
 */
const Composer = forwardRef(function Composer({ value, onChange, onSend, sending = false, note }, ref) {
  const ids = { base: useId(), voice: useId(), lang: useId() }
  const canSend = Boolean(onSend) && value.trim().length > 0 && !sending
  const addSpeech = useCallback((text) => onChange((current) => appendTranscript(current, text, MAX_MESSAGE)), [onChange])
  const voice = useVoiceInput({ onText: addSpeech })

  function send() {
    if (!canSend) return
    voice.stop() // Never keep listening into a message that has gone.
    onSend(value.trim())
  }

  const describedBy = [note ? ids.base : null, voice.state.message ? ids.voice : null].filter(Boolean).join(' ') || undefined

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault()
        send()
      }}
      className="border-t border-line bg-canvas px-4 pb-[max(1rem,env(safe-area-inset-bottom))] pt-3 sm:px-6"
    >
      <div className="flex items-end gap-2 rounded-card border border-line bg-white p-2 focus-within:border-brand-strong">
        <label htmlFor={`${ids.base}-input`} className="sr-only">
          Message Genie
        </label>
        <textarea
          id={`${ids.base}-input`}
          ref={ref}
          rows={1}
          value={value}
          maxLength={MAX_MESSAGE}
          onChange={(event) => onChange(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault()
              send()
            }
          }}
          placeholder="Tell Genie what you want to eat…"
          aria-describedby={describedBy}
          className="max-h-40 min-h-11 flex-1 resize-none bg-transparent px-3 py-2.5 text-base leading-6 placeholder:text-muted focus:outline-none [field-sizing:content]"
        />
        {voice.supported ? (
          <button
            type="button"
            onClick={voice.toggle}
            aria-pressed={voice.listening}
            aria-label={voice.listening ? 'Stop voice input' : 'Speak your message'}
            className={`inline-flex size-11 shrink-0 items-center justify-center rounded-field border ${
              voice.listening
                ? 'border-danger bg-danger-pale text-danger'
                : 'border-line bg-surface text-ink hover:border-brand-strong hover:text-brand-deep'
            }`}
          >
            <MicIcon className="size-5" />
          </button>
        ) : null}
        <button
          type="submit"
          disabled={!canSend}
          aria-label="Send message"
          className="inline-flex size-11 shrink-0 items-center justify-center rounded-field bg-brand-strong text-white hover:bg-brand-deep disabled:cursor-not-allowed disabled:bg-brand-strong/40"
        >
          <svg viewBox="0 0 20 20" className="size-5" aria-hidden="true">
            <path d="M10 16V4m0 0-5 5m5-5 5 5" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </button>
      </div>

      {voice.supported ? (
        <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted">
          <label htmlFor={ids.lang} className="inline-flex min-h-11 items-center gap-2 sm:min-h-0">
            Voice language
            <select
              id={ids.lang}
              value={voice.lang}
              onChange={(event) => voice.setLang(event.target.value)}
              className="min-h-11 rounded-field border border-line bg-white px-2 text-base text-ink focus:border-brand-strong focus:outline-none sm:min-h-8 sm:text-xs"
            >
              {VOICE_LANGS.map((item) => (
                <option key={item.value} value={item.value}>
                  {item.label}
                </option>
              ))}
            </select>
          </label>
          {voice.listening ? (
            <span className="inline-flex items-center gap-2 font-semibold text-danger">
              <span className="size-2 rounded-full bg-danger" aria-hidden="true" />
              {voice.state.status === 'starting' ? 'Starting the microphone…' : 'Listening… press the microphone to stop.'}
            </span>
          ) : null}
          {voice.listening && voice.state.interim ? (
            <span className="min-w-0 basis-full truncate italic" aria-hidden="true">
              Hearing: {voice.state.interim}
            </span>
          ) : null}
        </div>
      ) : null}

      {/* Spoken once, politely: listening started or stopped, never every word heard. */}
      <p className="sr-only" role="status">
        {voice.state.status === 'listening' ? 'Listening. Speak now. Your words go into the message box; nothing is sent until you press Send.' : ''}
      </p>

      {voice.state.message ? (
        <p id={ids.voice} role="alert" className="mt-2 flex items-start justify-between gap-3 rounded-field border border-warning/30 bg-warning-pale px-3 py-2 text-sm text-warning">
          <span>{voice.state.message}</span>
          <button type="button" onClick={voice.dismiss} className="shrink-0 font-semibold underline underline-offset-4 pointer-coarse:min-h-11">
            Dismiss
          </button>
        </p>
      ) : null}

      {note ? (
        <p id={ids.base} className="mt-2 text-xs text-muted">
          {note}
        </p>
      ) : null}
    </form>
  )
})

export default Composer
