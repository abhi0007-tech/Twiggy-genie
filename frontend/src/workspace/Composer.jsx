import { forwardRef, useId } from 'react'

/**
 * The message box. Enter sends, Shift+Enter adds a line. Without `onSend` the
 * send button stays disabled and `note` explains why.
 */
const Composer = forwardRef(function Composer({ value, onChange, onSend, sending = false, note }, ref) {
  const noteId = useId()
  const canSend = Boolean(onSend) && value.trim().length > 0 && !sending

  function send() {
    if (canSend) onSend(value.trim())
  }

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault()
        send()
      }}
      className="border-t border-line bg-canvas px-4 pb-[max(1rem,env(safe-area-inset-bottom))] pt-3 sm:px-6"
    >
      <div className="flex items-end gap-2 rounded-card border border-line bg-white p-2 focus-within:border-brand-strong">
        <label htmlFor={`${noteId}-input`} className="sr-only">
          Message Genie
        </label>
        <textarea
          id={`${noteId}-input`}
          ref={ref}
          rows={1}
          value={value}
          maxLength={2000}
          onChange={(event) => onChange(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault()
              send()
            }
          }}
          placeholder="Tell Genie what you want to eat…"
          aria-describedby={note ? noteId : undefined}
          className="max-h-40 min-h-11 flex-1 resize-none bg-transparent px-3 py-2.5 text-[15px] leading-6 placeholder:text-muted/80 focus:outline-none [field-sizing:content]"
        />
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
      {note ? (
        <p id={noteId} className="mt-2 text-xs text-muted">
          {note}
        </p>
      ) : null}
    </form>
  )
})

export default Composer
