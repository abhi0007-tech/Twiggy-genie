import { Link } from 'react-router-dom'
import { ALLERGENS, DIETS } from '../api/contract.js'
import { plainMessage } from '../api/messages.js'
import { useAuth } from '../auth/context.js'
import { BrandIcon } from '../components/brand/Brand.jsx'
import Alert from '../components/ui/Alert.jsx'
import Button from '../components/ui/Button.jsx'
import Spinner from '../components/ui/Spinner.jsx'
import { minutes, rupees } from '../format.js'
import { reviewState } from '../chat/review.js'
import { useCart } from './context.js'
import { requestLimits } from './limits.js'
import useRestaurantName from './useRestaurantName.js'

const SAFETY_REASONS = {
  DIET_VIOLATION: 'Conflicts with your diet',
  ALLERGEN_VIOLATION: 'Lists one of your allergens',
}

function BagIcon({ className }) {
  return (
    <svg viewBox="0 0 24 24" className={className} fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
      <path d="M5 8h14l-1 12H6L5 8Z" strokeLinejoin="round" />
      <path d="M9 10V6.5a3 3 0 0 1 6 0V10" strokeLinecap="round" />
    </svg>
  )
}

function Chip({ tone = 'hard', children }) {
  const tones = {
    hard: 'border-ink/15 bg-white text-ink',
    soft: 'border-dashed border-line bg-transparent text-muted',
  }
  return <li className={`rounded-full border px-3 py-1 text-xs font-semibold ${tones[tone]}`}>{children}</li>
}

/** Limits that apply to this cart: hard ones solid, the soft preferred budget dashed. */
function Limits({ cart, profile }) {
  const hard = requestLimits(cart)
  const soft = []
  const diet = DIETS.find((item) => item.value === profile?.diet)
  if (diet) hard.push(diet.label)
  for (const allergen of profile?.allergens ?? []) {
    const known = ALLERGENS.find((item) => item.value === allergen)
    hard.push(`No listed ${known ? known.label.split(' (')[0].toLowerCase() : allergen}`)
  }
  const preferred = cart.budget_source === 'profile' ? cart.budget_limit : cart.budget_limit === null ? profile?.default_budget : null
  if (preferred !== null && preferred !== undefined) soft.push(`Preferred ${rupees(preferred)} (soft)`)
  if (!hard.length && !soft.length) return null
  return (
    <section aria-label="Limits for this order" className="border-b border-line pb-4">
      <h3 className="text-xs font-semibold uppercase tracking-wide text-muted">Your limits</h3>
      <ul className="mt-2 flex flex-wrap gap-2">
        {hard.map((text) => (
          <Chip key={text}>{text}</Chip>
        ))}
        {soft.map((text) => (
          <Chip key={text} tone="soft">
            {text}
          </Chip>
        ))}
      </ul>
    </section>
  )
}

function warningText(code, cart) {
  if (code === 'UNKNOWN_ALLERGEN') return "Some dishes can't be checked against an allergy you listed. They are not confirmed safe."
  if (code === 'PROFILE_BUDGET_EXCEEDED') return `Over your preferred budget of ${rupees(cart.budget_limit)}. You'll be asked to confirm before ordering.`
  if (code === 'HIGH_TOTAL') return "This is a high-value order (over ₹2,000). You'll be asked to confirm before ordering."
  return `Warning: ${code}`
}

function CartItem({ item, disabled, pending, onSet, onRemove }) {
  const busy = pending?.dishId === item.dish_id
  return (
    <li className="py-4">
      <div className="flex items-start gap-3">
        <div className="flex size-12 shrink-0 items-center justify-center rounded-field border border-line bg-white" aria-hidden="true">
          <BrandIcon className="size-7 opacity-70" />
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex items-start justify-between gap-3">
            <p className="font-semibold leading-snug">{item.name}</p>
            <p className="shrink-0 font-semibold">{rupees(item.line_total)}</p>
          </div>
          <p className="text-sm text-muted">{rupees(item.unit_price)} each</p>
          {item.safety.status === 'unverified' ? (
            <p className="mt-1 text-sm font-medium text-warning">Allergens not verified for you</p>
          ) : null}
          {item.safety.status === 'blocked' ? (
            <p className="mt-1 text-sm font-medium text-danger">
              {SAFETY_REASONS[item.safety.reason_code] ?? 'Not allowed for you'}. Remove it to continue.
            </p>
          ) : null}
          <div className="mt-2 flex items-center justify-between gap-3">
            <div className="inline-flex items-center rounded-field border border-line bg-white" role="group" aria-label={`Quantity of ${item.name}`}>
              <button
                type="button"
                onClick={() => onSet(item.dish_id, item.quantity - 1)}
                disabled={disabled || item.quantity <= 1}
                aria-label={`Decrease ${item.name}`}
                className="inline-flex size-9 items-center justify-center rounded-l-field pointer-coarse:size-11 text-lg font-semibold text-brand-strong hover:bg-brand-pale hover:text-brand-deep disabled:text-muted/50 disabled:hover:bg-transparent"
              >
                −
              </button>
              <span className="inline-flex min-w-8 items-center justify-center text-sm font-semibold" aria-live="polite">
                {busy ? <Spinner label="Updating" className="size-4 text-brand-strong" /> : item.quantity}
              </span>
              <button
                type="button"
                onClick={() => onSet(item.dish_id, item.quantity + 1)}
                disabled={disabled}
                aria-label={`Increase ${item.name}`}
                className="inline-flex size-9 items-center justify-center rounded-r-field pointer-coarse:size-11 text-lg font-semibold text-brand-strong hover:bg-brand-pale hover:text-brand-deep disabled:text-muted/50 disabled:hover:bg-transparent"
              >
                +
              </button>
            </div>
            <button
              type="button"
              onClick={() => onRemove(item.dish_id)}
              disabled={disabled}
              className="text-sm font-semibold text-muted underline-offset-4 hover:text-danger hover:underline disabled:text-muted/50 disabled:no-underline"
            >
              Remove <span className="sr-only">{item.name}</span>
            </button>
          </div>
        </div>
      </div>
    </li>
  )
}

function EmptyCart() {
  return (
    <div className="flex flex-1 flex-col items-center justify-center px-6 py-12 text-center">
      <div className="relative">
        <BagIcon className="size-28 text-muted/60" />
        <BrandIcon className="absolute left-1/2 top-[58%] size-10 -translate-x-1/2 -translate-y-1/2" />
      </div>
      <p className="mt-6 text-xl font-bold">Nothing in your cart yet</p>
      <p className="mt-1 text-muted">Ask Genie to find something delicious.</p>
    </div>
  )
}

function NeedsProfile({ missing }) {
  const text =
    missing === 'ADDRESS_REQUIRED'
      ? 'Add a delivery address so Genie knows which restaurants can reach you.'
      : 'Save your food preferences and a delivery address before Genie can fill your cart.'
  return (
    <div className="flex flex-1 flex-col items-center justify-center px-6 py-12 text-center">
      <BrandIcon className="size-16" />
      <p className="mt-4 text-xl font-bold">Finish your profile</p>
      <p className="mt-1 max-w-xs text-muted">{text}</p>
      <Link
        to="/onboarding"
        className="mt-5 inline-flex min-h-11 items-center rounded-field bg-brand-strong px-5 font-semibold text-white hover:bg-brand-deep"
      >
        Finish your profile
      </Link>
    </div>
  )
}

/** The right-hand panel: the server's cart, its limits and the order total. */
/**
 * `locked` (Genie is working on a turn) disables the cart buttons so two changes never race.
 * `onReview` is the Review order button; it stays disabled while `approvalPending` or anything else is pending.
 */
export default function CartPanel({ profile, locked = false, onReview, approvalPending = false, reviewing = false }) {
  const { token } = useAuth()
  const cart = useCart()
  const view = cart.cart
  const restaurantName = useRestaurantName(token, view?.restaurant_id, view?.address_id)
  const items = view?.items ?? []
  const disabled = cart.pending !== null || locked
  const review = reviewState({
    itemCount: items.length,
    cartReady: cart.status === 'ready',
    cartBusy: cart.pending !== null,
    chatBusy: locked,
    approvalPending,
  })

  return (
    <aside aria-labelledby="cart-title" className="flex min-h-0 flex-col bg-surface/60 lg:border-l lg:border-line">
      <div className="flex items-center gap-3 border-b border-line px-5 py-4 sm:px-6">
        <BagIcon className="size-7 text-ink" />
        <h2 id="cart-title" className="text-2xl font-bold">
          Your cart
        </h2>
      </div>

      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto px-5 sm:px-6">
        {cart.status === 'loading' ? (
          <div className="flex flex-1 items-center justify-center py-12 text-brand-strong">
            <Spinner label="Loading your cart" className="size-7" />
          </div>
        ) : null}
        {cart.status === 'needs-profile' ? <NeedsProfile missing={cart.missing} /> : null}
        {cart.status === 'error' ? (
          <Alert
            tone="error"
            title="Couldn't load your cart"
            className="my-4"
            action={
              <Button size="sm" variant="secondary" onClick={cart.refresh}>
                Retry
              </Button>
            }
          >
            {plainMessage(cart.error, 'Please try again.')}
          </Alert>
        ) : null}
        {cart.status === 'ready' ? (
          <>
            {cart.actionError ? (
              <Alert tone="error" className="mt-4" action={
                <button type="button" onClick={cart.clearActionError} className="text-sm font-semibold underline underline-offset-4">
                  Dismiss
                </button>
              }>
                {cart.actionError.message}
              </Alert>
            ) : null}
            {items.length === 0 ? (
              <EmptyCart />
            ) : (
              <div className="pt-4">
                {restaurantName ? <p className="text-lg font-bold">{restaurantName}</p> : null}
                <ul className="divide-y divide-line" aria-label="Items in your cart">
                  {items.map((item) => (
                    <CartItem
                      key={item.dish_id}
                      item={item}
                      disabled={disabled}
                      pending={cart.pending}
                      onSet={cart.setQuantity}
                      onRemove={cart.remove}
                    />
                  ))}
                </ul>
                {view.warning_codes.length ? (
                  <ul className="space-y-2 pb-4">
                    {view.warning_codes.map((code) => (
                      <li key={code} className="rounded-field border border-warning/30 bg-warning-pale px-3 py-2 text-sm text-warning">
                        {warningText(code, view)}
                      </li>
                    ))}
                  </ul>
                ) : null}
              </div>
            )}
            <div className="mt-auto pt-2">
              <Limits cart={view} profile={profile} />
            </div>
          </>
        ) : null}
      </div>

      <div className="border-t border-line px-5 py-4 sm:px-6">
        {items.length && view.delivery_minutes > 0 ? (
          <p className="mb-2 text-sm text-muted">Estimated delivery: about {minutes(view.delivery_minutes)}</p>
        ) : null}
        <div className="flex items-center justify-between gap-4">
          <p className="flex items-baseline gap-3">
            <span className="font-semibold">Total</span>
            <span className="text-2xl font-extrabold">{rupees(view?.total ?? 0)}</span>
          </p>
          <Button
            size="lg"
            onClick={onReview}
            disabled={review.disabled || reviewing || !onReview}
            loading={reviewing}
            aria-describedby={review.reason ? 'review-note' : undefined}
          >
            Review order
          </Button>
        </div>
        {review.reason && !reviewing ? (
          <p id="review-note" className="mt-2 text-xs text-muted">
            {review.reason}
          </p>
        ) : null}
      </div>
    </aside>
  )
}
