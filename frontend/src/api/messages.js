// Plain words for every error code the backend can send to this app (backend/services,
// backend/approval, backend/api and the shared handlers), plus the two this client makes
// itself (NETWORK_ERROR, VALIDATION_ERROR). Screens with their own wording check theirs
// first and fall back to these.
import { ApiError } from './errors.js'

export const ERROR_MESSAGES = {
  // Set-up and addresses
  PROFILE_REQUIRED: 'Save your food preferences first.',
  ADDRESS_REQUIRED: 'Add a delivery address first.',
  ADDRESS_NOT_FOUND: "That delivery address can't be found. Choose one of your saved addresses.",
  CITY_MISMATCH: "This restaurant doesn't deliver to your address's city.",
  // Catalogue and cart
  RESTAURANT_NOT_FOUND: 'This restaurant could not be found.',
  RESTAURANT_CLOSED: 'This restaurant is closed right now, so it can’t take orders.',
  RESTAURANT_MISMATCH: 'Your cart already has dishes from another restaurant. A cart holds one restaurant at a time.',
  DISH_NOT_FOUND: 'This dish is no longer available.',
  CART_ITEM_NOT_FOUND: 'That dish is no longer in your cart. Your cart has been refreshed.',
  INVALID_QUANTITY: 'That quantity is not allowed.',
  DIET_VIOLATION: 'This dish doesn’t fit your diet.',
  ALLERGEN_VIOLATION: 'This dish lists one of your allergens.',
  BUDGET_EXCEEDED: 'That would go over the budget limit set in your chat.',
  ETA_EXCEEDED: 'That would make delivery take longer than the time limit set in your chat.',
  LIMIT_LOOSENING_NOT_ALLOWED: 'Limits can only be made stricter here. Ask Genie to change a limit, then confirm it.',
  INVALID_LIMIT_CHANGE: 'That limit change is not allowed.',
  EMPTY_CART: 'Your cart is empty. Add a dish first.',
  // Approvals and checkout
  NO_PENDING_APPROVAL: "There's nothing waiting for your approval any more, so nothing was done.",
  APPROVAL_USED: 'That request was already used, so nothing was done again.',
  APPROVAL_EXPIRED: 'That request expired, so nothing was done.',
  CART_CHANGED: 'Your cart changed after this was prepared, so nothing was ordered.',
  CONFIRMATION_NOT_FOUND: "That order preview can't be found, so nothing was ordered.",
  CONFIRMATION_USED: 'That order preview was already used, so nothing was ordered again.',
  CONFIRMATION_EXPIRED: 'That order preview expired, so nothing was ordered.',
  CONFIRMATION_STALE: 'Your cart changed after the preview, so nothing was ordered.',
  CONFIRMATION_SUPERSEDED: 'A newer order preview replaced this one, so nothing was ordered.',
  WARNINGS_NOT_ACKNOWLEDGED: 'Tick "I understand" under the warnings, then confirm again.',
  // Orders
  ORDER_NOT_FOUND: "This order can't be found.",
  ORDER_NOT_CANCELLABLE: 'This order can no longer be cancelled: orders can be cancelled only until they are out for delivery.',
  // Chat and the AI service
  CONVERSATION_NOT_FOUND: "This chat can't be found any more. Start a new chat to continue.",
  LLM_UNAVAILABLE: "Genie's AI service is overloaded right now. Please try again in a minute.",
  LLM_RATE_LIMITED: 'Genie has reached its AI usage limit for now. Please try again later.',
  LLM_NOT_CONFIGURED: "Genie's AI isn't set up on this server yet.",
  LLM_AUTH_FAILED: "Genie's AI service is unavailable right now. Please try again later.",
  // Shared
  INVALID_ARGUMENTS: 'That request was not valid. Please check it and try again.',
  NOT_FOUND: 'That was not found.',
  INTERNAL_ERROR: 'Something went wrong on our side. Please try again.',
  NETWORK_ERROR: "Can't reach Twiggy Genie. Check your connection and try again.",
  VALIDATION_ERROR: 'Please check the highlighted fields.',
}

/**
 * The words to show for a failed call: the code's plain message, else the API
 * error's own message (the backend's plain sentence, or the client's message for the
 * HTTP status), else `fallback` for anything that is not an API error.
 */
export function plainMessage(error, fallback = 'Something went wrong. Please try again.') {
  if (error?.code && ERROR_MESSAGES[error.code]) return ERROR_MESSAGES[error.code]
  if (error instanceof ApiError && error.message) return error.message
  return fallback
}
