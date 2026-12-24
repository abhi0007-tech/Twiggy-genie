// The Review order button (POST /api/chat/{id}/review). Pure: no React, no network.
// The server runs every check (allergies, limits, city, opening); this only decides
// when the button may be pressed and words the server's rejection.
import { plainMessage } from '../api/messages.js'

/**
 * Whether Review order can be pressed now, and why not. It stays disabled while
 * anything is pending: a chat turn or Confirm/Decline running, a cart change in
 * flight, or an approval card waiting for an answer.
 *
 * @param {{itemCount: number, cartReady: boolean, cartBusy: boolean, chatBusy: boolean, approvalPending: boolean}} state
 * @returns {{disabled: boolean, reason: string|null}}
 */
export function reviewState({ itemCount, cartReady, cartBusy, chatBusy, approvalPending }) {
  if (!cartReady || itemCount === 0) return { disabled: true, reason: null }
  if (approvalPending) return { disabled: true, reason: 'Confirm or decline the order waiting in the chat first.' }
  if (chatBusy) return { disabled: true, reason: 'Genie is still working. You can review when it has finished.' }
  if (cartBusy) return { disabled: true, reason: 'Updating your cart…' }
  return { disabled: false, reason: null }
}

const MESSAGES = {
  EMPTY_CART: 'Your cart is empty. Add a dish before reviewing your order.',
  ALLERGEN_VIOLATION: "A dish in your cart conflicts with an allergy you've told Genie about. Remove it before reviewing your order.",
  RESTAURANT_CLOSED: 'This restaurant is closed right now, so the order cannot be reviewed.',
  CITY_MISMATCH: "This restaurant doesn't deliver to the selected address's city.",
  BUDGET_EXCEEDED: 'Your cart is over the budget limit you set. Remove something, or ask Genie to raise the limit.',
  ETA_EXCEEDED: 'Delivery would take longer than the time limit you set. Ask Genie to change the limit or choose another dish.',
  ADDRESS_NOT_FOUND: "That delivery address can't be found. Choose one of your saved addresses.",
  CONVERSATION_NOT_FOUND: "This chat can't be found any more. Start a new chat, then review your order.",
  NETWORK_ERROR: "Couldn't reach Twiggy Genie, so the order wasn't reviewed. Check your connection and try again.",
}

/** Plain words for a failed review; the server's own message is the fallback. */
export function reviewErrorMessage(error) {
  if (error?.code && MESSAGES[error.code]) return MESSAGES[error.code]
  if (error?.status === 401) return 'Your session has ended. Please sign in again.'
  return plainMessage(error, 'The order could not be reviewed. Please try again.')
}

/**
 * Review the cart: a chat with no conversation yet gets one first (POST
 * /api/conversations), and `adopt` makes it the chat's conversation straight away,
 * so later chat turns continue it even if the review itself is rejected.
 *
 * @param {{conversationId: string|null, create: () => Promise<{conversation_id: string}>,
 *   review: (conversationId: string) => Promise<any>, adopt: (conversationId: string) => void}} steps
 */
export async function runReview({ conversationId, create, review, adopt }) {
  let id = conversationId
  if (!id) {
    id = (await create()).conversation_id
    adopt(id)
  }
  return { conversationId: id, response: await review(id) }
}
