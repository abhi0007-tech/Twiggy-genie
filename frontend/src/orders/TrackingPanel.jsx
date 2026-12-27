import { useEffect, useRef, useState } from 'react'
import Alert from '../components/ui/Alert.jsx'
import Button from '../components/ui/Button.jsx'
import Spinner from '../components/ui/Spinner.jsx'
import { addressText, countdown, shortId } from '../chat/approval.js'
import { rupees } from '../format.js'
import { STEP_LABELS, canCancel, clockTime, isTerminal, secondsUntil, statusAnnouncement, stepStates } from './tracking.js'

/** Ticks once a second while `active`; only the visible countdown uses it. */
function useNow(active) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!active) return undefined
    setNow(Date.now())
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [active])
  return now
}

const MARKERS = {
  done: 'border-success bg-success text-white',
  current: 'border-brand-strong bg-brand-pale text-brand-deep',
  upcoming: 'border-line bg-surface text-muted',
  skipped: 'border-line bg-surface text-muted',
}

function Stepper({ order }) {
  const { steps, cancelled, cancelledAt, known } = stepStates(order)
  return (
    <>
      {known ? null : <p className="text-sm text-muted">The latest status can't be shown here yet. It updates on its own.</p>}
      <ol aria-label="Order progress" className="space-y-3">
        {steps.map((step) => {
          const time = clockTime(step.at)
          return (
            <li key={step.status} aria-current={step.state === 'current' ? 'step' : undefined} className="flex items-start gap-3">
              <span aria-hidden="true" className={`mt-0.5 grid size-6 shrink-0 place-items-center rounded-full border-2 text-xs font-bold ${MARKERS[step.state]}`}>
                {step.state === 'done' ? '✓' : step.state === 'current' ? '•' : ''}
              </span>
              <span className="min-w-0">
                <span className={`block text-[15px] ${step.state === 'current' ? 'font-bold text-ink' : step.state === 'done' ? 'font-semibold text-ink' : 'text-muted'}`}>
                  {step.label}
                </span>
                <span className="block text-xs text-muted">
                  {step.state === 'done' && time ? time : null}
                  {step.state === 'current' ? `Now${time ? `, since ${time}` : ''}` : null}
                  {step.state === 'upcoming' ? 'Not yet' : null}
                  {step.state === 'skipped' ? 'Not reached' : null}
                </span>
              </span>
            </li>
          )
        })}
        {cancelled ? (
          <li aria-current="step" className="flex items-start gap-3">
            <span aria-hidden="true" className="mt-0.5 grid size-6 shrink-0 place-items-center rounded-full border-2 border-danger bg-danger-pale text-xs font-bold text-danger">
              ×
            </span>
            <span>
              <span className="block text-[15px] font-bold text-danger">{STEP_LABELS.CANCELLED}</span>
              {clockTime(cancelledAt) ? <span className="block text-xs text-muted">{clockTime(cancelledAt)}</span> : null}
            </span>
          </li>
        ) : null}
      </ol>
    </>
  )
}

/** The order's own next_status_at, never an older event's. Hidden when the server sends none. */
function NextUpdate({ order }) {
  const live = !isTerminal(order.status) && Boolean(order.next_status_at)
  const now = useNow(live)
  if (!live) return null
  const seconds = secondsUntil(order.next_status_at, now)
  if (seconds === null) return null
  const at = clockTime(order.next_status_at)
  return (
    <p className="text-sm text-muted">
      {/* The ticking number is hidden from screen readers; the fixed time is read instead. */}
      <span aria-hidden="true">{seconds > 0 ? `Next update in ${countdown(seconds)}` : 'Next update due now'}</span>
      {at ? <span className="sr-only">Next update expected at {at}.</span> : null}
    </p>
  )
}

function CancelOrderDialog({ open, order, onKeep, onConfirm }) {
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
      aria-labelledby="cancel-order-title"
      aria-describedby="cancel-order-body"
      onCancel={(event) => {
        event.preventDefault()
        onKeep()
      }}
      className="m-auto w-[min(28rem,calc(100vw-2rem))] rounded-card border border-line bg-surface p-6 text-ink backdrop:bg-ink/40"
    >
      <h2 id="cancel-order-title" className="text-xl font-bold">
        Cancel this order?
      </h2>
      <div id="cancel-order-body" className="mt-3 space-y-3 text-[15px]">
        <p>
          Order {shortId(order.id)} from {order.restaurant_name} ({rupees(order.total)}) will be cancelled and won't be
          delivered. This can't be undone.
        </p>
        <p className="text-muted">
          Orders can be cancelled only until they are out for delivery. If the order has left the restaurant by the time
          this reaches it, the order stays as it is.
        </p>
      </div>
      <div className="mt-6 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button variant="secondary" onClick={onKeep}>
          Keep my order
        </Button>
        <Button variant="danger" onClick={onConfirm}>
          Cancel order
        </Button>
      </div>
    </dialog>
  )
}

/** Replaces the cart panel while an order is on its way. */
export default function TrackingPanel({ tracking }) {
  const { order, phase, cancelling, notice, cancel, retry } = tracking
  const [confirming, setConfirming] = useState(false)
  const cancelButton = useRef(null)
  const address = addressText(order.address)
  const estimate = clockTime(order.estimated_delivery_at)
  const cancellable = canCancel(order)

  // Once the order is out for delivery the dialog has nothing to offer.
  useEffect(() => {
    if (!cancellable) setConfirming(false)
  }, [cancellable])

  function keep() {
    setConfirming(false)
    cancelButton.current?.focus()
  }

  function confirm() {
    setConfirming(false)
    cancel()
  }

  return (
    <aside aria-labelledby="tracking-title" className="flex min-h-0 flex-col bg-surface/60 lg:border-l lg:border-line">
      <div className="border-b border-line px-5 py-4 sm:px-6">
        <h2 id="tracking-title" className="text-2xl font-bold">
          Your order
        </h2>
        <p className="text-sm text-muted">
          Order {shortId(order.id)} from {order.restaurant_name}
        </p>
      </div>

      <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-5 py-4 sm:px-6">
        {phase === 'reconnecting' ? (
          <p className="flex items-center gap-2 text-sm text-muted">
            <Spinner className="size-4" /> Live updates paused. Reconnecting…
          </p>
        ) : null}
        {phase === 'stalled' ? (
          <Alert
            tone="warning"
            title="Live updates stopped"
            action={
              <Button size="sm" variant="secondary" onClick={retry}>
                Try again
              </Button>
            }
          >
            The status below may be out of date.
          </Alert>
        ) : null}

        <section aria-label="Delivery" className="space-y-1">
          {estimate ? <p className="text-[15px] font-semibold">Estimated delivery by {estimate}</p> : null}
          <NextUpdate order={order} />
        </section>

        <Stepper order={order} />

        <section aria-labelledby="tracking-items" className="border-t border-line pt-4">
          <h3 id="tracking-items" className="text-xs font-semibold uppercase tracking-wide text-muted">
            Items
          </h3>
          <ul className="mt-2 space-y-1 text-[15px]">
            {order.items.map((item, index) => (
              <li key={`${item.name}-${index}`} className="flex justify-between gap-3">
                <span>
                  {item.quantity} × {item.name}
                </span>
                <span>{rupees(item.line_total)}</span>
              </li>
            ))}
          </ul>
          <p className="mt-3 flex justify-between gap-3 font-semibold">
            <span>Total</span>
            <span>{rupees(order.total)}</span>
          </p>
          {address ? <p className="mt-3 text-sm text-muted">Delivering to {address}</p> : null}
        </section>

        {notice ? <Alert tone={notice.tone}>{notice.text}</Alert> : null}
      </div>

      {cancellable ? (
        <div className="border-t border-line px-5 py-4 sm:px-6">
          <Button ref={cancelButton} variant="secondary" onClick={() => setConfirming(true)} disabled={cancelling} loading={cancelling}>
            Cancel order
          </Button>
          <CancelOrderDialog open={confirming} order={order} onKeep={keep} onConfirm={confirm} />
        </div>
      ) : null}
    </aside>
  )
}

/** A finished order, shown above the cart (usable again as normal). */
export function OrderDoneBanner({ tracking }) {
  const { order, notice, dismiss } = tracking
  const last = order.status_history.find((entry) => entry.status === order.status)
  const at = clockTime(last?.created_at)
  const word = order.status === 'DELIVERED' ? 'delivered' : 'cancelled'
  return (
    <div className="border-b border-line bg-surface px-5 py-3 sm:px-6">
      <div className="flex items-start justify-between gap-3">
        <p className="text-sm">
          <span className="font-semibold">
            Order {shortId(order.id)} from {order.restaurant_name} was {word}
            {at ? ` at ${at}` : ''}.
          </span>
          {notice?.tone === 'error' ? <span className="mt-1 block text-danger">{notice.text}</span> : null}
        </p>
        <Button size="sm" variant="ghost" onClick={dismiss}>
          Hide
        </Button>
      </div>
    </div>
  )
}

/** Always mounted: reads each status change once, politely, never the countdown. */
export function OrderAnnouncer({ order }) {
  return (
    <p className="sr-only" aria-live="polite">
      {statusAnnouncement(order)}
    </p>
  )
}
