// One function per existing backend route (backend/api/*.py). Identity always comes
// from the bearer token; no call sends a user ID. Each reply is checked by shapes.js
// before it reaches a screen.
import { ApiError, eventStream, request } from './client.js'
import { asAddresses, asCart, asChatResponse, asConversation, asMenu, asOrder, asOrders, asProfile, asSearch, asSuggestions, asTokens } from './shapes.js'

/** @typedef {import('./contract.js').AuthTokens} AuthTokens */

const path = (value) => encodeURIComponent(value)

export const authApi = {
  /** POST /api/auth/login -> AuthTokens (401 on a wrong email or password). */
  login: (email, password) => request('/api/auth/login', { method: 'POST', body: { email, password } }).then(asTokens),
  /** POST /api/auth/register -> AuthTokens (409 if the email is taken; password 8-128 chars). */
  register: (email, password) =>
    request('/api/auth/register', { method: 'POST', body: { email, password } }).then(asTokens),
}

export const profileApi = {
  /** GET /api/profile. Resolves to null when no profile is saved yet (HTTP 404). */
  async get(token) {
    try {
      return asProfile(await request('/api/profile', { token }))
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) return null
      throw error
    }
  },
  /** PUT /api/profile with {diet, allergens, default_budget}. */
  save: (token, profile) => request('/api/profile', { method: 'PUT', token, body: profile }).then(asProfile),
}

export const addressApi = {
  list: (token) => request('/api/addresses', { token }).then(asAddresses),
  create: (token, address) => request('/api/addresses', { method: 'POST', token, body: address }),
  update: (token, id, address) => request(`/api/addresses/${path(id)}`, { method: 'PUT', token, body: address }),
  remove: (token, id) => request(`/api/addresses/${path(id)}`, { method: 'DELETE', token }),
}

export const catalogueApi = {
  /** GET /api/restaurants/search: text matches dish and restaurant names. */
  search: (token, filters, { signal } = {}) =>
    request('/api/restaurants/search', { token, query: filters, signal }).then(asSearch),
  /** GET /api/restaurants/{id}/menu */
  menu: (token, restaurantId, addressId) =>
    request(`/api/restaurants/${path(restaurantId)}/menu`, { token, query: { address_id: addressId } }).then(asMenu),
}

export const suggestionsApi = {
  /** GET /api/suggestions: up to 8 dishes for the India time of day. 404 PROFILE_REQUIRED or ADDRESS_REQUIRED. */
  get: (token, { signal } = {}) => request('/api/suggestions', { token, signal }).then(asSuggestions),
}

// backend/api/cart.py. Bodies never carry limit fields; limits change only through
// the backend's tighten-only paths.
export const cartApi = {
  /** GET /api/cart. 404 PROFILE_REQUIRED or ADDRESS_REQUIRED until both are saved. */
  get: (token) => request('/api/cart', { token }).then(asCart),
  /** POST /api/cart/items: adds to any quantity already in the cart. */
  add: (token, dishId, quantity) =>
    request('/api/cart/items', { method: 'POST', token, body: { dish_id: dishId, quantity } }).then(asCart),
  /** PUT /api/cart/items/{dish_id}: sets the exact quantity. */
  setQuantity: (token, dishId, quantity) =>
    request(`/api/cart/items/${path(dishId)}`, { method: 'PUT', token, body: { quantity } }).then(asCart),
  /** DELETE /api/cart/items/{dish_id} */
  remove: (token, dishId) => request(`/api/cart/items/${path(dishId)}`, { method: 'DELETE', token }).then(asCart),
}

export const chatApi = {
  /**
   * POST /api/chat/stream: one turn as server-sent events. Omit conversationId to
   * start a new conversation; addressId is one of the user's saved addresses.
   */
  stream: (token, { message, conversationId = null, addressId = null }, { signal } = {}) =>
    eventStream('/api/chat/stream', {
      method: 'POST',
      token,
      signal,
      body: {
        message,
        ...(conversationId ? { conversation_id: conversationId } : {}),
        ...(addressId ? { address_id: addressId } : {}),
      },
    }),
  /** POST /api/chat/{id}/approve: runs the server's stored pending approval only. */
  approve: (token, conversationId, acknowledgeWarnings = false) =>
    request(`/api/chat/${path(conversationId)}/approve`, {
      method: 'POST',
      token,
      body: { acknowledge_warnings: acknowledgeWarnings },
    }).then(asChatResponse),
  /**
   * POST /api/chat/{id}/review: the Review order button. The server previews the
   * current cart (no model) and stores it as the pending approval.
   */
  review: (token, conversationId, addressId = null) =>
    request(`/api/chat/${path(conversationId)}/review`, {
      method: 'POST',
      token,
      body: addressId ? { address_id: addressId } : {},
    }).then(asChatResponse),
  /** POST /api/chat/{id}/decline */
  decline: (token, conversationId) =>
    request(`/api/chat/${path(conversationId)}/decline`, { method: 'POST', token }).then(asChatResponse),
}

export const conversationsApi = {
  /** POST /api/conversations: a new, empty conversation (201 {conversation_id}). */
  create: (token) => request('/api/conversations', { method: 'POST', token }).then(asConversation),
}

export const ordersApi = {
  /** GET /api/orders: newest first, at most 20; active=true leaves out DELIVERED and CANCELLED. */
  list: (token, { active = false } = {}) =>
    request('/api/orders', { token, query: active ? { active: 'true' } : undefined }).then(asOrders),
  /** GET /api/orders/{id} -> OrderDetailRead */
  get: (token, orderId, { signal } = {}) => request(`/api/orders/${path(orderId)}`, { token, signal }).then(asOrder),
  /** POST /api/orders/{id}/cancel with {confirm: true}: the user's own button, never the agent. 409 ORDER_NOT_CANCELLABLE. */
  cancel: (token, orderId) =>
    request(`/api/orders/${path(orderId)}/cancel`, { method: 'POST', token, body: { confirm: true } }).then(asOrder),
  /** GET /api/orders/{id}/events: `status` events until DELIVERED or CANCELLED, as an async iterator. */
  statusEvents: (token, orderId, { signal } = {}) => eventStream(`/api/orders/${path(orderId)}/events`, { token, signal }),
}
