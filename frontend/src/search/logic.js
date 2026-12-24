// Direct search logic over backend/services/catalogue.py and the cart REST routes.
// Pure functions: no React, no network.
import { plainMessage } from '../api/messages.js'

/** Search returns at most this many dishes (SearchFilters.limit, 1-100). */
export const SEARCH_LIMIT = 100

/**
 * The search form as GET /api/restaurants/search parameters. Only supported
 * filters; empty values are left out. Returns {filters} or {errors}.
 */
export function searchFilters(form) {
  const errors = {}
  const filters = { limit: SEARCH_LIMIT }
  const text = form.text.trim()
  if (text.length > 200) errors.text = 'Use 200 characters or fewer.'
  else if (text) filters.text = text
  if (form.vegOnly) filters.veg = true
  const price = String(form.maxPrice ?? '').trim()
  if (price) {
    if (!/^\d{1,10}(\.\d{1,2})?$/.test(price)) errors.maxPrice = 'Enter an amount in rupees, like 300.'
    else filters.max_price = price
  }
  if (form.minRating) filters.min_rating = form.minRating
  return Object.keys(errors).length ? { errors } : { filters }
}

/**
 * Search results are dishes, each carrying its restaurant. Group them into
 * restaurants, keeping the server's order (by restaurant id).
 */
export function groupByRestaurant(items) {
  const groups = new Map()
  for (const item of items) {
    const { restaurant, ...dish } = item
    if (!groups.has(restaurant.id)) groups.set(restaurant.id, { restaurant, dishes: [] })
    groups.get(restaurant.id).dishes.push(dish)
  }
  return [...groups.values()]
}

export const VEG_LABELS = { veg: 'Veg', egg: 'Egg', nonveg: 'Non-veg' }

const SAFETY_TEXT = {
  DIET_VIOLATION: "Doesn't fit your diet",
  ALLERGEN_VIOLATION: 'Lists one of your allergens',
  UNKNOWN_ALLERGEN: 'Allergens not verified for you',
}

/** What the server's safety result means for this dish, in plain words. */
export function safetyNote(safety) {
  if (!safety || safety.status === 'eligible') return null
  return { tone: safety.status === 'blocked' ? 'danger' : 'warning', text: SAFETY_TEXT[safety.reason_code] ?? 'Not checked' }
}

/**
 * Add only for dishes the server did not block. This is stricter than the
 * server, never looser: the server still checks every add.
 */
export function canAdd(dish, restaurant) {
  return dish.safety?.status !== 'blocked' && restaurant?.is_open !== false
}

const ADD_ERRORS = {
  RESTAURANT_MISMATCH:
    'Your cart already has dishes from another restaurant. A cart holds one restaurant at a time, so remove those items first if you want this one.',
  ALLERGEN_VIOLATION: 'This dish lists one of your allergens, so it can’t be added.',
  DIET_VIOLATION: 'This dish doesn’t fit your diet, so it can’t be added.',
  RESTAURANT_CLOSED: 'This restaurant is closed right now, so it can’t take orders.',
  CITY_MISMATCH: 'This restaurant is outside your delivery city.',
  PROFILE_REQUIRED: 'Save your food preferences before adding dishes.',
  ADDRESS_REQUIRED: 'Add a delivery address before adding dishes.',
  BUDGET_EXCEEDED: 'Adding this would go over the budget limit set in your chat.',
  ETA_EXCEEDED: 'Adding this would make delivery take longer than the time limit set in your chat.',
  DISH_NOT_FOUND: 'This dish is no longer available.',
  RESTAURANT_NOT_FOUND: 'This restaurant could not be found.',
  NETWORK_ERROR: "Couldn't reach Twiggy Genie. Check your cart, then try again.",
}

/** Codes where the fix is on the profile page. */
export const SETUP_CODES = new Set(['PROFILE_REQUIRED', 'ADDRESS_REQUIRED'])

/** A plain message for a failed add, from the backend's fixed code. */
export function addErrorMessage(result) {
  return ADD_ERRORS[result?.code] ?? result?.message ?? 'That dish could not be added. Please try again.'
}

/** Search and menu loading errors share the same codes. */
export function loadErrorMessage(error) {
  return ADD_ERRORS[error?.code] ?? plainMessage(error)
}

/**
 * The add flow: POST one item, then read the cart again. Nothing is retried;
 * a failure keeps the server's cart as it was and returns the reason.
 */
export async function addDish(dishId, { add, refresh }) {
  const result = await add(dishId, 1, { quiet: true })
  if (result.ok) {
    await refresh()
    return { ok: true, text: 'Added to your cart.' }
  }
  if (result.skipped) return { ok: false, skipped: true }
  return { ok: false, code: result.code ?? null, setup: SETUP_CODES.has(result.code), text: addErrorMessage(result) }
}
