import { useEffect, useId, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useAuth } from '../auth/context.js'

/** Initials button with a small menu: profile and sign out. No name exists, so the email's initial. */
export default function ProfileMenu({ address } = {}) {
  const { user, signOut } = useAuth()
  const [open, setOpen] = useState(false)
  const menuId = useId()
  const root = useRef(null)
  const button = useRef(null)
  const initial = (user?.email?.trim()[0] ?? '?').toUpperCase()

  useEffect(() => {
    if (!open) return undefined
    // The first item that is shown (the address item is hidden on wider screens).
    const items = [...(root.current?.querySelectorAll('[role="menuitem"]') ?? [])]
    items.find((item) => item.getClientRects().length > 0)?.focus()
    const onPointer = (event) => {
      if (!root.current?.contains(event.target)) setOpen(false)
    }
    const onKey = (event) => {
      if (event.key === 'Escape') {
        setOpen(false)
        button.current?.focus()
      }
    }
    document.addEventListener('pointerdown', onPointer)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('pointerdown', onPointer)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  return (
    <div ref={root} className="relative">
      <button
        ref={button}
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={menuId}
        aria-label={`Account menu for ${user?.email ?? 'your account'}`}
        className="inline-flex min-h-11 items-center gap-1.5 rounded-full p-0.5 hover:bg-brand-pale sm:p-1"
      >
        <span className="inline-flex size-10 items-center justify-center rounded-full bg-brand-pale font-bold text-ink">{initial}</span>
        <svg viewBox="0 0 16 16" className="hidden size-4 text-muted sm:block" aria-hidden="true">
          <path d="m4 6 4 4 4-4" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </button>
      {open ? (
        <div
          id={menuId}
          role="menu"
          aria-label="Account"
          className="absolute right-0 z-30 mt-2 w-[min(16rem,calc(100vw-1.5rem))] rounded-card border border-line bg-surface p-2 shadow-lg shadow-ink/5"
        >
          <p className="truncate px-3 py-2 text-sm text-muted">{user?.email}</p>
          {/* Phones have no room for the address in the header, so it is here. */}
          <Link role="menuitem" to="/profile" className="flex min-h-11 flex-col justify-center rounded-field px-3 py-1 hover:bg-brand-pale focus:bg-brand-pale sm:hidden">
            <span className="text-xs text-muted">Delivering to</span>
            <span className="truncate font-semibold">{address ? `${address.label} · ${address.city}` : 'Add an address'}</span>
          </Link>
          <Link role="menuitem" to="/profile" className="flex min-h-11 items-center rounded-field px-3 font-semibold hover:bg-brand-pale focus:bg-brand-pale">
            Profile & preferences
          </Link>
          <button
            type="button"
            role="menuitem"
            onClick={signOut}
            className="flex min-h-11 w-full items-center rounded-field px-3 text-left font-semibold hover:bg-brand-pale focus:bg-brand-pale"
          >
            Sign out
          </button>
        </div>
      ) : null}
    </div>
  )
}
