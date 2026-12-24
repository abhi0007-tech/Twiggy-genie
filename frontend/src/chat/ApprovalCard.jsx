import { useEffect, useId, useRef, useState } from 'react'
import Button from '../components/ui/Button.jsx'
import { minutes, rupees } from '../format.js'
import { cardStatus, countdown, orderCardLines } from './approval.js'

const TITLES = {
  place_order: 'Review your order',
  clear_cart: 'Clear your cart?',
  relax_limits: 'Change your limit?',
  cancel_order: 'Cancel your order?',
  save_allergy_to_profile: 'Save this allergy?',
}

function useNow(active) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!active) return undefined
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [active])
  return now
}

/**
 * The approval card for one approval_request event. Only text the server sent is
 * shown (never the confirmation id). Confirm and Decline call the conversation's
 * stored pending approval; `active` is false once a newer request or a result
 * replaced this one.
 */
export default function ApprovalCard({ event, active, deciding, onConfirm, onDecline }) {
  const isOrder = event.action === 'place_order'
  const needsAcknowledgement = Boolean(event.needs_acknowledgement)
  const [acknowledged, setAcknowledged] = useState(false)
  const now = useNow(active)
  const status = cardStatus({ expiresAt: event.expires_at, now, pending: deciding !== null, needsAcknowledgement, acknowledged })
  const card = useRef(null)
  const ids = { title: useId(), ack: useId(), expiry: useId() }
  const expiresAt = new Date(event.expires_at)
  const expiryText = Number.isNaN(expiresAt.getTime())
    ? null
    : expiresAt.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })

  // Move focus to a new card so keyboard and screen reader users land on it.
  useEffect(() => {
    if (active) card.current?.focus()
  }, [active])

  if (!active) {
    return (
      <p className="mt-3 rounded-field border border-line bg-surface px-3 py-2 text-sm text-muted">
        {isOrder ? 'This order preview' : 'This request'} is no longer active.
      </p>
    )
  }

  return (
    <section
      ref={card}
      tabIndex={-1}
      aria-labelledby={ids.title}
      className="mt-3 rounded-card border-2 border-brand-strong/40 bg-surface p-4 focus:outline-none focus-visible:outline-3 focus-visible:outline-brand-strong sm:p-5"
    >
      <h3 id={ids.title} className="text-lg font-bold">
        {TITLES[event.action] ?? 'Your approval is needed'}
      </h3>

      {isOrder ? (
        <>
          {orderCardLines(event).length ? (
            <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
              {orderCardLines(event).map((line) => (
                <div key={line.label} className="contents">
                  <dt className="font-semibold text-muted">{line.label}</dt>
                  <dd className="min-w-0 break-words">{line.text}</dd>
                </div>
              ))}
            </dl>
          ) : null}
          <ul className="mt-3 divide-y divide-line" aria-label="Items">
            {(event.items ?? []).map((item, index) => (
              <li key={`${item.name}-${index}`} className="flex justify-between gap-3 py-2 text-[15px]">
                <span className="min-w-0 break-words">
                  {item.quantity} × {item.name}
                </span>
                <span className="shrink-0 font-semibold">{rupees(item.line_total)}</span>
              </li>
            ))}
          </ul>
          <div className="mt-1 flex items-baseline justify-between border-t border-line pt-3">
            <span className="font-semibold">Total</span>
            <span className="text-xl font-extrabold">{rupees(event.total)}</span>
          </div>
          {event.delivery_minutes ? (
            <p className="mt-1 text-sm text-muted">Estimated delivery: about {minutes(event.delivery_minutes)}</p>
          ) : null}
        </>
      ) : (
        <p className="mt-2 text-[15px]">{event.summary}</p>
      )}

      {(event.warnings ?? []).length ? (
        <ul className="mt-3 space-y-2" aria-label="Warnings">
          {event.warnings.map((line) => (
            <li key={line} className="rounded-field border border-warning/30 bg-warning-pale px-3 py-2 text-sm text-warning">
              {line}
            </li>
          ))}
        </ul>
      ) : null}

      {needsAcknowledgement && !status.expired ? (
        <label htmlFor={ids.ack} className="mt-3 flex min-h-11 cursor-pointer items-center gap-3 rounded-field border border-line bg-white px-3">
          <input
            id={ids.ack}
            type="checkbox"
            checked={acknowledged}
            disabled={deciding !== null}
            onChange={(change) => setAcknowledged(change.target.checked)}
            className="size-5 accent-brand-strong"
          />
          <span className="font-semibold">I understand</span>
        </label>
      ) : null}

      {status.expired ? (
        <p role="alert" className="mt-3 rounded-field border border-warning/30 bg-warning-pale px-3 py-2 text-sm font-medium text-warning">
          This request expired. Ask Genie to review again.
        </p>
      ) : (
        <p id={ids.expiry} className="mt-3 text-sm text-muted">
          {/* The ticking number is hidden from screen readers; the fixed time is read once. */}
          <span aria-hidden="true">Expires in {countdown(status.secondsLeft)}</span>
          {expiryText ? <span className="sr-only">This request expires at {expiryText}.</span> : null}
        </p>
      )}

      <div className="mt-4 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button variant="secondary" size="lg" onClick={onDecline} disabled={!status.canDecline} loading={deciding === 'decline'}>
          {isOrder ? 'Decline order' : 'Decline'}
        </Button>
        <Button
          size="lg"
          onClick={() => onConfirm(status.acknowledgeWarnings)}
          disabled={!status.canConfirm}
          loading={deciding === 'approve'}
          aria-describedby={status.expired ? undefined : ids.expiry}
        >
          {isOrder ? 'Confirm order' : 'Confirm'}
        </Button>
      </div>
      {needsAcknowledgement && !acknowledged && !status.expired ? (
        <p className="mt-2 text-right text-xs text-muted">Tick "I understand" to enable Confirm.</p>
      ) : null}
    </section>
  )
}
