// Approval card logic, from backend/approval/flow.py. Pure functions: no React, no network.
import { rupees } from '../format.js'

const RESULT_TYPES = new Set(['order_placed', 'action_done', 'action_failed', 'approval_invalid', 'declined'])

/** First block of a UUID, for display: "3f2a9c1e-..." -> "3f2a9c1e". */
export function shortId(id) {
  return String(id ?? '').split('-')[0]
}

/**
 * Which approval card is active after a batch of events (a chat turn or an
 * approve/decline response): the last new approval_request, else none once any
 * result arrived or the cart changed (the server voids the old one), else unchanged.
 */
export function nextActiveApproval(current, events, { cartChanged = false } = {}) {
  let next = current
  let resolved = cartChanged
  for (const event of events) {
    if (event.type === 'approval_request') {
      next = event
      resolved = false
    } else if (RESULT_TYPES.has(event.type)) {
      next = null
      resolved = true
    }
  }
  return resolved ? null : next
}

/**
 * What the card allows right now. `expiresAt` is the server's time; `now` is
 * the browser clock, used only to count down to it.
 */
export function cardStatus({ expiresAt, now, pending, needsAcknowledgement, acknowledged }) {
  const deadline = Date.parse(expiresAt)
  const secondsLeft = Number.isFinite(deadline) ? Math.max(0, Math.ceil((deadline - now) / 1000)) : 0
  const expired = secondsLeft === 0
  return {
    secondsLeft,
    expired,
    canConfirm: !pending && !expired && (!needsAcknowledgement || acknowledged),
    canDecline: !pending,
    // Only a ticked box sends true.
    acknowledgeWarnings: Boolean(needsAcknowledgement && acknowledged),
  }
}

/** "Home, 12 MG Road, Bengaluru": the parts the server sent, empty ones left out. */
export function addressText(address) {
  if (!address || typeof address !== 'object') return null
  const parts = [address.label, address.address_line, address.city].filter((part) => typeof part === 'string' && part.trim())
  return parts.length ? parts.join(', ') : null
}

const SOURCES = { request: 'set in this chat', profile: 'your saved budget' }

/**
 * The order card's extra lines (restaurant, address, limits) as {label, text}.
 * A null or missing field is left out.
 */
export function orderCardLines(event) {
  const lines = []
  if (event?.restaurant_name) lines.push({ label: 'From', text: event.restaurant_name })
  const address = addressText(event?.address)
  if (address) lines.push({ label: 'Deliver to', text: address })
  const limits = event?.limits ?? {}
  if (limits.budget_limit !== null && limits.budget_limit !== undefined) {
    const source = SOURCES[limits.budget_source]
    lines.push({ label: 'Budget limit', text: `${rupees(limits.budget_limit)}${source ? ` (${source})` : ''}` })
  }
  if (limits.eta_limit_minutes !== null && limits.eta_limit_minutes !== undefined) {
    const source = SOURCES[limits.eta_source]
    lines.push({ label: 'Delivery limit', text: `${limits.eta_limit_minutes} min${source ? ` (${source})` : ''}` })
  }
  return lines
}

/** "Order placed from Spice Route: 2 × Paneer Tikka. Total ₹480. Delivering to Home, Bengaluru. Order 3f2a9c1e." */
export function orderPlacedText(event) {
  const items = (event.items ?? []).map((item) => `${item.quantity} × ${item.name}`).join(', ')
  const address = addressText(event.address)
  return [
    `Order placed${event.restaurant_name ? ` from ${event.restaurant_name}` : ''}${items ? `: ${items}` : ''}.`,
    `Total ${rupees(event.total)}.`,
    address ? `Delivering to ${address}.` : null,
    `Order ${shortId(event.order_id)}.`,
  ].filter(Boolean).join(' ')
}

export const CART_CHANGED_NOTE = 'The cart changed. Review your order again.'

/**
 * After a cart panel change: a successful change voids the open approval (the server
 * refuses it with CART_CHANGED), so the card closes with a note. A failed or skipped
 * change, or no open card, changes nothing.
 *
 * @returns {{activeApproval: object|null, note: string|null}}
 */
export function afterPanelChange(activeApproval, result) {
  if (!activeApproval || result?.ok !== true) return { activeApproval, note: null }
  return { activeApproval: null, note: CART_CHANGED_NOTE }
}

/** "4:05" */
export function countdown(seconds) {
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`
}

const INVALID = {
  NO_PENDING_APPROVAL: "There's nothing waiting for your approval any more, so nothing was done.",
  APPROVAL_USED: 'That request was already used, so nothing was done again.',
  APPROVAL_EXPIRED: 'That request expired, so nothing was done.',
  CART_CHANGED: 'Your cart changed after this was prepared, so nothing was ordered.',
}

const DONE = {
  clear_cart: 'Your cart is empty now, and its request limits are removed.',
  relax_limits: 'Done. Your limit was changed.',
  save_allergy_to_profile: 'Saved to your profile allergies.',
}

/**
 * Plain messages for an approve/decline response. `reply` is the server's own
 * text, used where it carries the reason (a failed action).
 */
export function resultMessages(events, reply) {
  const messages = []
  for (const event of events) {
    switch (event.type) {
      case 'order_placed':
        messages.push({ tone: 'success', text: orderPlacedText(event) })
        break
      case 'declined':
        messages.push({ tone: 'info', text: event.action === 'place_order' ? 'Okay, nothing was ordered.' : 'Okay, nothing was changed.' })
        break
      case 'action_done':
        messages.push({
          tone: 'success',
          text: event.action === 'cancel_order' ? `Order ${shortId(event.order_id)} is cancelled.` : (DONE[event.action] ?? 'Done.'),
        })
        break
      case 'action_failed':
        messages.push({ tone: 'error', text: reply || `That couldn't be done (${event.code ?? 'unknown reason'}). Nothing else changed.` })
        break
      case 'approval_invalid':
        messages.push({ tone: 'warning', text: INVALID[event.code] ?? 'That request is no longer valid, so nothing was done.' })
        break
      case 'warnings':
        messages.push({ tone: 'warning', text: 'Please read the warnings on the new request, tick the box and press Confirm.' })
        break
      default:
        break
    }
  }
  // A failed action's server reply already mentions the new preview.
  if (events.some((event) => event.type === 'approval_request') && events.some((event) => event.type === 'approval_invalid')) {
    messages.push({ tone: 'info', text: "Here's a fresh request to review." })
  }
  return messages
}
