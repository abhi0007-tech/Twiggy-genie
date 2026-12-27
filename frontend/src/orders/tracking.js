// Order tracking state. Pure: no React, no network. The server decides every status
// (backend/simulator/orders.py); nothing here advances an order on a client timer.
import { plainMessage } from '../api/messages.js'

export const STEPS = ['PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED']
const TERMINAL = new Set(['DELIVERED', 'CANCELLED'])
// Matches the server (backend/services/orders.py): cancel until the order is out for delivery.
const CANCELLABLE = new Set(['PLACED', 'ACCEPTED', 'PREPARING'])

export const STEP_LABELS = {
  PLACED: 'Order placed',
  ACCEPTED: 'Accepted by the restaurant',
  PREPARING: 'Being prepared',
  OUT_FOR_DELIVERY: 'Out for delivery',
  DELIVERED: 'Delivered',
  CANCELLED: 'Cancelled',
}

export const isTerminal = (status) => TERMINAL.has(status)
export const canCancel = (order) => Boolean(order) && CANCELLABLE.has(order.status)

// REST writes times with Z and SSE with +00:00, so compare instants, not text.
const sameTime = (a, b) => (a ?? null) === (b ?? null) || (a != null && b != null && Date.parse(a) === Date.parse(b))

// CANCELLED ends the order wherever it happens, so it ranks above every stage.
const rank = (status) => (status === 'CANCELLED' ? STEPS.length : STEPS.indexOf(status))

/**
 * Apply one `status` event from GET /api/orders/{id}/events. Its data is
 * {id, status, created_at, order_id, estimated_delivery_at, next_status_at}.
 * The stream replays the whole history on each connect, and each event's
 * next_status_at comes from that event's own status. Only an event at least as
 * new as the order's current status may change status or next_status_at, so an
 * older replayed value never replaces the order's own. History gains missing
 * steps either way.
 */
export function applyStatusEvent(order, data) {
  if (!order || !data || data.order_id !== order.id || rank(data.status) < 0) return order
  const history = order.status_history.some((entry) => entry.status === data.status)
    ? order.status_history
    : [...order.status_history, { status: data.status, created_at: data.created_at }].sort(
        (a, b) => rank(a.status) - rank(b.status),
      )
  if (rank(data.status) < rank(order.status)) return history === order.status_history ? order : { ...order, status_history: history }
  const nextStatusAt = data.next_status_at ?? null
  const estimate = data.estimated_delivery_at ?? order.estimated_delivery_at
  if (data.status === order.status && history === order.status_history && sameTime(nextStatusAt, order.next_status_at) && sameTime(estimate, order.estimated_delivery_at)) {
    return order
  }
  return {
    ...order,
    status: data.status,
    status_history: history,
    next_status_at: data.next_status_at ?? null,
    estimated_delivery_at: data.estimated_delivery_at ?? order.estimated_delivery_at,
  }
}

/**
 * The stepper: each of the five stages as done, current or upcoming, with the time
 * from status_history when it happened. A cancelled order keeps the stages it
 * reached as done and marks the rest as not reached.
 */
export function stepStates(order) {
  const at = Object.fromEntries((order?.status_history ?? []).map((entry) => [entry.status, entry.created_at]))
  const cancelled = order?.status === 'CANCELLED'
  const current = cancelled ? -1 : STEPS.indexOf(order?.status)
  const steps = STEPS.map((status, index) => {
    let state
    if (cancelled) state = at[status] ? 'done' : 'skipped'
    else if (index < current || (index === current && status === 'DELIVERED')) state = 'done'
    else if (index === current) state = 'current'
    else state = 'upcoming'
    return { status, label: STEP_LABELS[status], state, at: at[status] ?? null }
  })
  // A status this page doesn't know yet: every stage shows as not reached, with a note.
  return { steps, cancelled, cancelledAt: at.CANCELLED ?? null, known: cancelled || current !== -1 }
}

/** Whole seconds from `now` (ms) until `iso`, never below 0; null when there is no time. */
export function secondsUntil(iso, now) {
  if (!iso) return null
  const time = Date.parse(iso)
  if (!Number.isFinite(time)) return null
  return Math.max(0, Math.ceil((time - now) / 1000))
}

/** The polite live-region sentence for a status. Changes only when the status does. */
export function statusAnnouncement(order) {
  if (!order) return ''
  const label = STEP_LABELS[order.status]
  return label ? `Order status: ${label}.` : ''
}

/** Words for a failed cancel; the server's message is the fallback. */
export function cancelErrorMessage(error) {
  if (error?.code === 'ORDER_NOT_CANCELLABLE') {
    return 'This order can no longer be cancelled: orders can be cancelled only until they are out for delivery. Its current status is shown below.'
  }
  if (error?.code === 'ORDER_NOT_FOUND') return "This order can't be found."
  if (error?.code === 'NETWORK_ERROR') return "Couldn't reach Twiggy Genie, so it's not certain the order was cancelled. The status below is refreshed."
  if (error?.status === 401) return 'Your session has ended. Please sign in again.'
  return plainMessage(error, 'The order could not be cancelled. Please try again.')
}

/** GET /api/orders?active=true is newest first: the order to show after a reload. */
export function newestActive(orders) {
  return Array.isArray(orders) ? (orders.find((order) => !isTerminal(order.status)) ?? null) : null
}

/**
 * Two views of the same order (the live stream and a REST reply, such as a cancel):
 * keep the one further along, so the panel never steps back.
 */
export function newerOrder(current, next) {
  if (!current || !next || current.id !== next.id) return next ?? current
  return rank(next.status) >= rank(current.status) ? next : current
}

/** "10:42 am" in the browser's own time zone; null for a missing or bad time. */
export function clockTime(iso) {
  const time = iso ? new Date(iso) : null
  return time && Number.isFinite(time.getTime()) ? time.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }) : null
}
