// Order again and recent orders. Pure: no React, no network. Every add goes through
// the cart's own POST /api/cart/items, so the server checks each dish as usual.
import { STEP_LABELS } from '../orders/tracking.js'
import { addErrorMessage, SETUP_CODES } from '../search/logic.js'

/** How many past orders the empty chat lists. */
export const RECENT_LIMIT = 5

/** The newest orders, as GET /api/orders returns them (newest first). */
export function recentOrders(orders) {
  return Array.isArray(orders) ? orders.slice(0, RECENT_LIMIT) : []
}

/** The lines Order again can add: a dish id and a quantity of at least 1. */
export function reorderLines(order) {
  return (order?.items ?? []).filter((line) => typeof line.dish_id === 'string' && line.dish_id && line.quantity >= 1)
}

/** "2 × Idli Sambar, 1 × Medu Vada" */
export function itemSummary(order) {
  return (order?.items ?? []).map((line) => `${line.quantity} × ${line.name}`).join(', ')
}

/** The order's status in plain words; an unknown status is shown as the server sent it. */
export function statusLabel(status) {
  return STEP_LABELS[status] ?? status ?? ''
}

/**
 * Add an order's dishes to the cart, one line at a time, each with its quantity.
 * A failed line is reported with the server's reason and the rest still go in;
 * nothing is retried and the cart is never cleared here. If another cart change
 * is running, it stops and says so. Reads the cart once at the end.
 *
 * @param {object} order an order from GET /api/orders
 * @param {{add: Function, refresh: Function}} cart the cart context
 * @returns {Promise<{added: number, total: number, failures: {name: string, code: string|null, text: string}[],
 *   busy: boolean, setup: boolean, text: string}>}
 */
export async function orderAgain(order, { add, refresh }) {
  const lines = reorderLines(order)
  const failures = []
  let added = 0
  let busy = false
  for (const line of lines) {
    const result = await add(line.dish_id, line.quantity, { quiet: true })
    if (result.ok) {
      added += 1
    } else if (result.skipped) {
      busy = true
      break
    } else {
      failures.push({ name: line.name, code: result.code ?? null, text: addErrorMessage(result) })
    }
  }
  if (added > 0) await refresh()
  const setup = failures.some((failure) => SETUP_CODES.has(failure.code))
  return { added, total: lines.length, failures, busy, setup, text: reorderSummary({ added, total: lines.length, busy }) }
}

/** One plain sentence for the outcome. */
export function reorderSummary({ added, total, busy }) {
  if (busy) return 'Another cart change is still running. Try Order again in a moment.'
  if (total === 0) return 'This order has no dishes that can be added again.'
  if (added === total) return total === 1 ? 'The dish was added to your cart.' : `All ${total} dishes were added to your cart.`
  if (added === 0) return total === 1 ? 'The dish could not be added.' : 'None of the dishes could be added.'
  return `${added} of ${total} dishes were added to your cart.`
}
