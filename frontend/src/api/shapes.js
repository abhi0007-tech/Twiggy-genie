// Checks on what the server sends, before the UI uses it. Pure: no React, no network.
// A reply missing what the screen needs becomes an ApiError with a plain message, so a
// malformed reply shows as a normal error state instead of breaking the page. Values
// are only checked and cleaned, never invented: a missing optional field stays empty.
import { ApiError } from './errors.js'

export const UNEXPECTED_REPLY = 'Twiggy Genie sent a reply this page could not read. Please try again.'

const unexpected = () => new ApiError({ status: 0, message: UNEXPECTED_REPLY })
const isObject = (value) => value !== null && typeof value === 'object' && !Array.isArray(value)
/** A string as is, a finite number as text, anything else null. */
const text = (value) => (typeof value === 'string' ? value : Number.isFinite(value) ? String(value) : null)
const texts = (value) => (Array.isArray(value) ? value.map(text).filter((item) => item !== null) : [])
const objects = (value) => (Array.isArray(value) ? value.filter(isObject) : [])
const amount = (value) => text(value) ?? '0'
const count = (value) => (Number.isFinite(Number(value)) ? Number(value) : 0)
const orNull = (value) => (value === undefined ? null : value)

function safety(value) {
  // No safety result means not checked: shown as unverified, never as safe.
  if (!isObject(value)) return { status: 'unverified', reason_code: null }
  return { ...value, status: text(value.status) ?? 'unverified', reason_code: text(value.reason_code) }
}

function restaurant(value) {
  if (!isObject(value) || text(value.id) === null) return null
  return {
    ...value,
    id: text(value.id),
    name: text(value.name) ?? 'Restaurant',
    cuisine: text(value.cuisine) ?? '',
    rating: text(value.rating) ?? '',
    // Only an explicit true counts as open, so an unclear reply never allows adding.
    is_open: value.is_open === true,
  }
}

function dish(value) {
  if (!isObject(value) || text(value.id) === null) return null
  return {
    ...value,
    id: text(value.id),
    name: text(value.name) ?? 'Dish',
    veg_type: text(value.veg_type),
    allergens: texts(value.allergens),
    safety: safety(value.safety),
  }
}

/** GET /api/restaurants/search */
export function asSearch(value) {
  if (!isObject(value) || !Array.isArray(value.items)) throw unexpected()
  const items = []
  for (const item of value.items) {
    const place = restaurant(item?.restaurant)
    const found = dish(item)
    if (place && found) items.push({ ...found, restaurant: place })
  }
  return { ...value, city: text(value.city) ?? 'your city', items }
}

/** GET /api/suggestions: {bucket, label, dishes} with the same dish shape as search. */
export function asSuggestions(value) {
  if (!isObject(value) || !Array.isArray(value.dishes) || text(value.label) === null) throw unexpected()
  const dishes = []
  for (const item of value.dishes) {
    const place = restaurant(item?.restaurant)
    const found = dish(item)
    if (place && found) dishes.push({ ...found, restaurant: place })
  }
  return { ...value, bucket: text(value.bucket), label: text(value.label), dishes }
}

/** GET /api/restaurants/{id}/menu */
export function asMenu(value) {
  const place = restaurant(value?.restaurant)
  if (!place || !Array.isArray(value.items)) throw unexpected()
  return { ...value, restaurant: place, items: value.items.map(dish).filter(Boolean) }
}

/** The cart routes (CartRead). */
export function asCart(value) {
  if (!isObject(value) || !Array.isArray(value.items)) throw unexpected()
  return {
    ...value,
    items: objects(value.items)
      .filter((item) => text(item.dish_id) !== null)
      .map((item) => ({
        ...item,
        dish_id: text(item.dish_id),
        name: text(item.name) ?? 'Dish',
        quantity: count(item.quantity),
        unit_price: amount(item.unit_price),
        line_total: amount(item.line_total),
        safety: safety(item.safety),
      })),
    total: amount(value.total),
    warning_codes: texts(value.warning_codes),
    budget_limit: orNull(value.budget_limit),
    budget_source: orNull(value.budget_source),
    eta_limit_minutes: orNull(value.eta_limit_minutes),
  }
}

const lineItems = (value) =>
  objects(value).map((item) => ({
    ...item,
    // The ordered dish, for Order again; null when the reply has none.
    dish_id: text(item.dish_id),
    name: text(item.name) ?? 'Dish',
    quantity: count(item.quantity),
    line_total: amount(item.line_total),
  }))

const address = (value) =>
  isObject(value) ? { label: text(value.label), address_line: text(value.address_line), city: text(value.city) } : null

/** GET /api/orders/{id} and the cancel reply (OrderDetailRead). An unknown status is kept as text. */
export function asOrder(value) {
  if (!isObject(value) || text(value.id) === null) throw unexpected()
  return {
    ...value,
    id: text(value.id),
    status: text(value.status) ?? '',
    restaurant_name: text(value.restaurant_name) ?? 'the restaurant',
    items: lineItems(value.items),
    total: amount(value.total),
    address: address(value.address),
    status_history: objects(value.status_history).filter((entry) => text(entry.status) !== null),
    estimated_delivery_at: text(value.estimated_delivery_at),
    next_status_at: text(value.next_status_at),
  }
}

/** GET /api/orders: entries that cannot be read are left out. */
export function asOrders(value) {
  if (!Array.isArray(value)) throw unexpected()
  return value.flatMap((item) => {
    try {
      return [asOrder(item)]
    } catch {
      return []
    }
  })
}

/** GET /api/addresses */
export function asAddresses(value) {
  if (!Array.isArray(value)) throw unexpected()
  return objects(value)
    .filter((item) => text(item.id) !== null)
    .map((item) => ({ ...item, id: text(item.id), label: text(item.label) ?? 'Address', city: text(item.city) ?? '', address_line: text(item.address_line) }))
}

/** GET/PUT /api/profile; null (no profile yet) stays null. */
export function asProfile(value) {
  if (value === null) return null
  if (!isObject(value)) throw unexpected()
  return { ...value, diet: text(value.diet), allergens: texts(value.allergens), default_budget: text(value.default_budget) }
}

/** POST /api/auth/login and /register (AuthTokens). */
export function asTokens(value) {
  if (!isObject(value) || typeof value.access_token !== 'string' || !isObject(value.user) || text(value.user.id) === null) {
    throw unexpected()
  }
  const seconds = Number(value.expires_in)
  return { ...value, expires_in: Number.isFinite(seconds) && seconds > 0 ? seconds : 0 }
}

/** POST /api/conversations */
export function asConversation(value) {
  if (!isObject(value) || text(value.conversation_id) === null) throw unexpected()
  return { conversation_id: text(value.conversation_id) }
}

const STRING_FIELDS = ['name', 'summary', 'action', 'code', 'order_id', 'conversation_id', 'expires_at', 'restaurant_name', 'status']

/**
 * One chat event, cleaned field by field, or null when it has no type. Fields the
 * screen shows as text are text or absent; lists are lists.
 */
export function asEvent(value) {
  if (!isObject(value) || typeof value.type !== 'string') return null
  const event = { ...value }
  for (const field of STRING_FIELDS) {
    if (field in event) {
      const cleaned = text(event[field])
      if (cleaned === null) delete event[field]
      else event[field] = cleaned
    }
  }
  if ('content' in event && typeof event.content !== 'string') delete event.content
  if ('items' in event) event.items = lineItems(event.items)
  for (const field of ['warnings', 'lines', 'codes']) if (field in event) event[field] = texts(event[field])
  if ('address' in event) event.address = address(event.address)
  if ('limits' in event && !isObject(event.limits)) event.limits = null
  return event
}

const asEvents = (value) => (Array.isArray(value) ? value.map(asEvent).filter(Boolean) : [])

/** The approve, decline and review replies (ChatResponse). */
export function asChatResponse(value) {
  if (!isObject(value)) throw unexpected()
  return { ...value, reply: text(value.reply), events: asEvents(value.events) }
}
