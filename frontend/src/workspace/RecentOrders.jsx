import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ordersApi } from '../api/endpoints.js'
import { useAuth } from '../auth/context.js'
import { useCart } from '../cart/context.js'
import Button from '../components/ui/Button.jsx'
import { rupees } from '../format.js'
import { itemSummary, orderAgain, recentOrders, reorderLines, statusLabel } from './reorder.js'

const placed = new Intl.DateTimeFormat('en-IN', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit', timeZone: 'Asia/Kolkata' })

function placedAt(iso) {
  const date = new Date(iso)
  return Number.isNaN(date.getTime()) ? '' : placed.format(date)
}

function Outcome({ outcome, onReview, reviewDisabled }) {
  return (
    <div className="mt-2 text-sm">
      <p className={outcome.added > 0 && outcome.failures.length === 0 ? 'text-success' : 'text-ink'}>{outcome.text}</p>
      {outcome.failures.length ? (
        <ul className="mt-1 space-y-0.5 text-danger">
          {outcome.failures.map((failure, index) => (
            <li key={`${failure.name}-${index}`}>
              {failure.name}: {failure.text}
            </li>
          ))}
        </ul>
      ) : null}
      {outcome.setup ? (
        <Link to="/onboarding" className="mt-1 inline-block font-semibold underline underline-offset-4">
          Finish your profile
        </Link>
      ) : null}
      {outcome.added > 0 ? (
        <Button size="sm" className="mt-2" onClick={onReview} disabled={reviewDisabled || !onReview}>
          Review order
        </Button>
      ) : null}
    </div>
  )
}

/**
 * The last orders from GET /api/orders, each with Order again. Hidden when there
 * are none or the list can't be read. Order again only adds; the cart is never
 * cleared here, and Review order is the usual button.
 */
export default function RecentOrders({ locked = false, onReview, reviewDisabled = false }) {
  const { token } = useAuth()
  const cart = useCart()
  const [state, setState] = useState({ status: 'loading', orders: [] })
  const [running, setRunning] = useState(null)
  const [outcomes, setOutcomes] = useState({})

  useEffect(() => {
    let current = true
    ordersApi.list(token).then(
      (orders) => current && setState({ status: 'ready', orders: recentOrders(orders) }),
      () => current && setState({ status: 'hidden', orders: [] }),
    )
    return () => {
      current = false
    }
  }, [token])

  async function onOrderAgain(order) {
    if (running) return
    setRunning(order.id)
    setOutcomes((previous) => ({ ...previous, [order.id]: null }))
    try {
      const outcome = await orderAgain(order, cart)
      setOutcomes((previous) => ({ ...previous, [order.id]: outcome }))
    } finally {
      setRunning(null)
    }
  }

  if (state.status === 'loading') {
    return <div className="mt-8 h-28 w-full animate-pulse rounded-card bg-brand-pale/50" aria-hidden="true" />
  }
  if (state.status !== 'ready' || state.orders.length === 0) return null

  return (
    <section className="mt-8 w-full text-left" aria-labelledby="recent-orders-heading">
      <h2 id="recent-orders-heading" className="text-lg font-bold">
        Your recent orders
      </h2>
      <ul className="mt-3 divide-y divide-line rounded-card border border-line bg-surface">
        {state.orders.map((order) => {
          const addable = reorderLines(order).length > 0
          return (
            <li key={order.id} className="p-3 sm:p-4">
              <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
                <p className="min-w-0 break-words font-semibold">{order.restaurant_name}</p>
                <p className="shrink-0 font-semibold">{rupees(order.total)}</p>
              </div>
              <p className="mt-0.5 text-sm text-muted">
                {[statusLabel(order.status), placedAt(order.placed_at)].filter(Boolean).join(' · ')}
              </p>
              <p className="mt-0.5 break-words text-sm">{itemSummary(order)}</p>
              <Button
                size="sm"
                className="mt-2"
                onClick={() => onOrderAgain(order)}
                disabled={!addable || locked || running !== null || cart.pending !== null}
                loading={running === order.id}
                aria-label={`Order again from ${order.restaurant_name}`}
              >
                Order again
              </Button>
              <div aria-live="polite">
                {outcomes[order.id] ? (
                  <Outcome outcome={outcomes[order.id]} onReview={onReview} reviewDisabled={reviewDisabled || locked} />
                ) : null}
              </div>
            </li>
          )
        })}
      </ul>
    </section>
  )
}
