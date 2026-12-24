import { useId, useState } from 'react'
import { Link } from 'react-router-dom'
import { BrandLogo } from '../components/brand/Brand.jsx'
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
          className="min-w-0 flex-1 bg-transparent text-[15px] placeholder:text-muted/80 focus:outline-none"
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
 */
export default function WorkspaceHeader({ address, onNewChat, newChatDisabled, onSearch }) {
  return (
    <header className="flex items-center gap-3 border-b border-line px-4 py-3 sm:gap-4 sm:px-6">
      <Link to="/" aria-label="Twiggy Genie home" className="shrink-0">
        <BrandLogo className="h-8 w-auto sm:h-10" />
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
        <button
          type="button"
          onClick={onNewChat}
          disabled={newChatDisabled}
          className="inline-flex min-h-11 items-center gap-1.5 rounded-field bg-brand-strong px-3 font-semibold text-white hover:bg-brand-deep disabled:cursor-not-allowed disabled:bg-brand-strong/50 sm:px-4"
        >
          <svg viewBox="0 0 16 16" className="size-4" aria-hidden="true">
            <path d="M8 3v10M3 8h10" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
          </svg>
          New chat
        </button>
        <ProfileMenu />
      </div>
    </header>
  )
}
