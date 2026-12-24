import { useEffect, useRef } from 'react'

/**
 * A phone bottom sheet: a native modal <dialog>, so focus stays inside it and
 * the page behind is inert. Closes on Escape, on the close button and on a tap
 * outside the sheet. Page scroll is locked while open, and focus goes back to
 * whatever had it before (the button that opened the sheet). No animation.
 *
 * `labelledBy` names the heading inside `children` that titles the sheet.
 */
export default function BottomSheet({ open, onClose, labelledBy, closeLabel = 'Close', children }) {
  const dialog = useRef(null)
  const opener = useRef(null)

  useEffect(() => {
    const element = dialog.current
    if (!element || !open) return undefined
    opener.current = document.activeElement
    const root = document.documentElement
    const previous = root.style.overflow
    root.style.overflow = 'hidden'
    if (!element.open) element.showModal()
    return () => {
      root.style.overflow = previous
      if (element.open) element.close()
      // The opener may have been replaced meanwhile (for example cart to order).
      if (opener.current instanceof HTMLElement && opener.current.isConnected) opener.current.focus()
    }
  }, [open])

  return (
    <dialog
      ref={dialog}
      aria-labelledby={labelledBy}
      onCancel={(event) => {
        event.preventDefault()
        onClose()
      }}
      onClick={(event) => {
        // A click on the dialog box itself, not its content, is a tap on the backdrop.
        if (event.target === event.currentTarget) onClose()
      }}
      className="mx-0 mb-0 mt-auto h-[85dvh] max-h-[85dvh] w-full max-w-none flex-col overflow-hidden rounded-t-card border border-line bg-canvas p-0 text-ink backdrop:bg-ink/40 open:flex"
    >
      <div className="relative flex shrink-0 justify-end px-3 pt-1">
        <span aria-hidden="true" className="absolute left-1/2 top-2 h-1.5 w-12 -translate-x-1/2 rounded-full bg-line" />
        <button
          type="button"
          onClick={onClose}
          className="inline-flex size-11 items-center justify-center rounded-field text-ink hover:bg-brand-pale"
        >
          <svg viewBox="0 0 20 20" className="size-5" aria-hidden="true">
            <path d="m5 5 10 10M15 5 5 15" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
          </svg>
          <span className="sr-only">{closeLabel}</span>
        </button>
      </div>
      <div className="flex min-h-0 flex-1 flex-col pb-[env(safe-area-inset-bottom)] pl-[env(safe-area-inset-left)] pr-[env(safe-area-inset-right)] [&>aside]:flex-1">
        {children}
      </div>
    </dialog>
  )
}
