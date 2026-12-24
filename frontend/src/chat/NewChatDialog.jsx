import { useEffect, useRef } from 'react'
import Button from '../components/ui/Button.jsx'

/**
 * Shown before New chat when the cart has request limits. It states what the
 * backend does: the first message of a new chat removes this chat's request limits
 * (budget and delivery time); cart items stay and saved preferences still apply.
 * It changes nothing itself: confirming only forgets the conversation here.
 */
export default function NewChatDialog({ open, limits, onCancel, onConfirm }) {
  const dialog = useRef(null)

  useEffect(() => {
    const element = dialog.current
    if (!element) return
    if (open && !element.open) element.showModal()
    if (!open && element.open) element.close()
  }, [open])

  return (
    <dialog
      ref={dialog}
      aria-labelledby="new-chat-title"
      aria-describedby="new-chat-body"
      onCancel={(event) => {
        event.preventDefault()
        onCancel()
      }}
      className="m-auto w-[min(28rem,calc(100vw-2rem))] rounded-card border border-line bg-surface p-6 text-ink backdrop:bg-ink/40"
    >
      <h2 id="new-chat-title" className="text-xl font-bold">
        Start a new chat?
      </h2>
      <div id="new-chat-body" className="mt-3 space-y-3 text-[15px]">
        <p>These limits came from this chat:</p>
        <ul className="flex flex-wrap gap-2">
          {limits.map((limit) => (
            <li key={limit} className="rounded-full border border-ink/15 bg-white px-3 py-1 text-sm font-semibold">
              {limit}
            </li>
          ))}
        </ul>
        <p>
          When you send the first message in the new chat, they are removed. Allergies you mentioned only in this chat
          don't carry over either.
        </p>
        <p className="text-muted">Your cart items stay, and your saved diet, allergies and preferred budget still apply.</p>
      </div>
      <div className="mt-6 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button variant="secondary" onClick={onCancel}>
          Keep this chat
        </Button>
        <Button onClick={onConfirm}>Start new chat</Button>
      </div>
    </dialog>
  )
}
