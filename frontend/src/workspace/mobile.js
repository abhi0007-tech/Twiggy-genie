// Phone layout helpers. Pure: no React, no DOM.
import { rupees } from '../format.js'
import { STEP_LABELS, isTerminal } from '../orders/tracking.js'

/** Below Tailwind's `sm` breakpoint the cart and tracking panel become a bottom sheet. */
export const PHONE_QUERY = '(max-width: 639.98px)'

/**
 * The header button that opens the bottom sheet. An order on its way shows its
 * status; otherwise the cart's item count (quantities added up) and total.
 *
 * @returns {{kind: 'cart'|'order', badge: string|null, label: string, sheet: string}}
 */
export function sheetButton({ cart, order }) {
  if (order && !isTerminal(order.status)) {
    const status = STEP_LABELS[order.status] ?? 'status not known yet'
    return { kind: 'order', badge: null, label: `Your order: ${status}. Open order tracking`, sheet: 'Your order' }
  }
  const items = cart?.items ?? []
  const count = items.reduce((sum, item) => sum + (Number(item.quantity) || 0), 0)
  if (count === 0) return { kind: 'cart', badge: null, label: 'Your cart is empty. Open cart', sheet: 'Your cart' }
  return {
    kind: 'cart',
    badge: count > 99 ? '99+' : String(count),
    label: `Your cart: ${count} ${count === 1 ? 'item' : 'items'}, total ${rupees(cart.total)}. Open cart`,
    sheet: 'Your cart',
  }
}

/** "Sign in · Twiggy Genie"; the bare name when there is no page title. */
export function pageTitle(title) {
  const text = typeof title === 'string' ? title.trim() : ''
  return text ? `${text} · Twiggy Genie` : 'Twiggy Genie'
}
