import { useId, useState } from 'react'
import { Link } from 'react-router-dom'
import { BrandIcon, BrandLogo } from '../components/brand/Brand.jsx'
import ProfileMenu from './ProfileMenu.jsx'

function PinIcon() {
  return (
    <svg viewBox="0 0 24 24" className="size-5 shrink-0 text-ink" fill="none" stroke="currentColor" strokeWidth="1.7" aria-hidden="true">
      <path d="M12 21s-6.5-6-6.5-11a6.5 6.5 0 0 1 13 0c0 5-6.5 11-6.5 11Z" strokeLinejoin="round" />
      <circle cx="12" cy="10" r="2.3" />
    </svg>
  )
}

function SearchIcon() {
  return (
    <svg viewBox="0 0 24 24" className="size-5 shrink-0" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
      <circle cx="11" cy="11" r="6.5" />
      <path d="m16 16 4 4" strokeLinecap="round" />
    </svg>
  )
}

function BagIcon() {
  return (
    <svg viewBox="0 0 24 24" className="size-5 shrink-0" fill="none" stroke="currentColor" strokeWidth="1.7" aria-hidden="true">
      <path d="M5 8h14l-1 12H6L5 8Z" strokeLinejoin="round" />
      <path d="M9 10V6.5a3 3 0 0 1 6 0V10" strokeLinecap="round" />
    </svg>
  )
}

function OrderIcon() {
  return (
    <svg viewBox="0 0 24 24" className="size-5 shrink-0" fill="none" stroke="currentColor" strokeWidth="1.7" aria-hidden="true">
      <path d="M3 7h11v9H3zM14 10h4l3 3v3h-7" strokeLinejoin="round" />
      <circle cx="7" cy="17.5" r="1.6" />
      <circle cx="17" cy="17.5" r="1.6" />
    </svg>
  )
}

/** Phones only: opens the cart, or the order tracking sheet while an order is on its way. */
function SheetButton({ sheet }) {
  const { state, onOpen, buttonRef } = sheet
  return (
    <button
      ref={buttonRef}
      type="button"
      onClick={onOpen}
      aria-haspopup="dialog"
      aria-label={state.label}
      className="relative inline-flex size-11 items-center justify-center rounded-field border border-line bg-surface hover:border-brand-strong"
    >
      {state.kind === 'order' ? <OrderIcon /> : <BagIcon />}
      {state.badge ? (
        <span aria-hidden="true" className="absolute -right-1.5 -top-1.5 inline-flex min-w-5 items-center justify-center rounded-full bg-brand-strong px-1 text-xs font-bold leading-5 text-white">
          {state.badge}
        </span>
      ) : null}
      {state.kind === 'order' ? (
        <span aria-hidden="true" className="absolute -right-1 -top-1 size-3 rounded-full border-2 border-canvas bg-success" />
      ) : null}
    </button>
  )
}

function HeaderSearch({ onSearch }) {
  const [text, setText] = useState('')
  const id = useId()
  return (
    <form
      role="search"
      aria-label="Search dishes or restaurants"
      onSubmit={(event) => {
        event.preventDefault()
        onSearch(text.trim())
      }}
      className="hidden min-w-0 max-w-md flex-1 md:flex"
    >
      <label htmlFor={id} className="sr-only">
        Search dishes or restaurants
      </label>
      <div className="flex min-h-11 w-full items-center gap-2 rounded-field border border-line bg-surface px-3 focus-within:border-brand-strong">
        <SearchIcon />
        <input
          id={id}
          type="search"
          value={text}
          maxLength={200}
          onChange={(event) => setText(event.target.value)}
          placeholder="Search dishes or restaurants"
          className="min-w-0 flex-1 bg-transparent text-base placeholder:text-muted focus:outline-none"
        />
      </div>
    </form>
  )
}

/**
 * Logo, direct search, delivery address, New chat and the account menu. The
 * search box is separate from the chat box: it opens the search view.
 *
 * The backend has no "selected address" setting: carts and Genie use the
 * earliest saved address, so this shows that address and links to the profile
 * instead of offering a switch that would change nothing.
 *
 * On phones `sheet` adds the cart button, the address moves into the account
 * menu, the logo becomes the icon and New chat keeps only its icon.
 */
export default function WorkspaceHeader({ address, onNewChat, newChatDisabled, onSearch, sheet = null }) {
  return (
    <header className="flex items-center gap-2 border-b border-line px-3 pb-3 pt-[max(0.75rem,env(safe-area-inset-top))] sm:gap-4 sm:px-6">
      <Link to="/" aria-label="Twiggy Genie home" className="inline-flex min-h-11 shrink-0 items-center">
        <BrandIcon className="size-9 sm:hidden" />
        <BrandLogo className="hidden h-10 w-auto sm:block" />
      </Link>
      <HeaderSearch onSearch={onSearch} />
      <div className="ml-auto flex items-center gap-2 sm:gap-3">
        <button
          type="button"
          onClick={() => onSearch('')}
          aria-label="Search dishes or restaurants"
          className="inline-flex size-11 items-center justify-center rounded-field border border-line bg-surface hover:border-brand-strong md:hidden"
        >
          <SearchIcon />
        </button>
        <Link
          to="/profile"
          aria-label={address ? `Delivering to ${address.label}, ${address.city}. Manage addresses` : 'Add a delivery address'}
          className="hidden min-h-11 max-w-64 items-center gap-2 rounded-field border border-line bg-surface px-3 hover:border-brand-strong sm:inline-flex"
        >
          <PinIcon />
          <span className="truncate text-sm font-medium">{address ? `${address.label} · ${address.city}` : 'Add an address'}</span>
        </Link>
        {sheet ? <SheetButton sheet={sheet} /> : null}
        <button
          type="button"
          onClick={onNewChat}
          disabled={newChatDisabled}
          className="inline-flex min-h-11 min-w-11 items-center justify-center gap-1.5 rounded-field bg-brand-strong px-3 font-semibold text-white hover:bg-brand-deep disabled:cursor-not-allowed disabled:bg-brand-strong/50 sm:px-4"
        >
          <svg viewBox="0 0 16 16" className="size-4" aria-hidden="true">
            <path d="M8 3v10M3 8h10" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
          </svg>
          <span className="sr-only sm:not-sr-only">New chat</span>
        </button>
        <ProfileMenu address={address} />
      </div>
    </header>
  )
}
