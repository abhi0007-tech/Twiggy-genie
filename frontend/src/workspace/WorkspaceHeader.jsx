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

/**
 * Logo, delivery address, New chat and the account menu. The header search box
 * is hidden until direct search is built (design/OVERRIDES.md, 05).
 *
 * The backend has no "selected address" setting: carts and Genie use the
 * earliest saved address, so this shows that address and links to the profile
 * instead of offering a switch that would change nothing.
 */
export default function WorkspaceHeader({ address, onNewChat, newChatDisabled }) {
  return (
    <header className="flex items-center gap-3 border-b border-line px-4 py-3 sm:gap-4 sm:px-6">
      <Link to="/" aria-label="Twiggy Genie home" className="shrink-0">
        <BrandLogo className="h-8 w-auto sm:h-10" />
      </Link>
      <div className="ml-auto flex items-center gap-2 sm:gap-3">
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
