import { API_BASE_URL } from '../config.js'

/** A failed API call, with the backend's own code and message when it sent one. */
export class ApiError extends Error {
  /**
   * @param {{status: number, code?: string|null, message: string, fieldErrors?: Record<string, string>}} details
   */
  constructor({ status, code = null, message, fieldErrors = {} }) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.fieldErrors = fieldErrors
  }
}

const NETWORK_MESSAGE = "Can't reach Twiggy Genie. Check your connection and try again."

function fallbackMessage(status) {
  if (status === 401) return 'Your session has ended. Please sign in again.'
  if (status === 404) return 'That was not found.'
  if (status === 503) return 'The service is temporarily unavailable. Please try again shortly.'
  if (status >= 500) return 'Something went wrong on our side. Please try again.'
  return 'The request could not be completed.'
}

/**
 * The backend sends three error shapes: {detail: "text"}, {detail: {code, message}}
 * and, for validation, {detail: [{loc, msg, type}]} (inputs are never echoed).
 */
function errorFromResponse(status, body) {
  const detail = body && typeof body === 'object' ? body.detail : undefined
  if (typeof detail === 'string') return new ApiError({ status, message: detail })
  if (Array.isArray(detail)) {
    const fieldErrors = {}
    for (const item of detail) {
      const field = Array.isArray(item?.loc) ? item.loc.slice(1).join('.') : ''
      if (field && !fieldErrors[field]) fieldErrors[field] = item.msg
    }
    return new ApiError({ status, code: 'VALIDATION_ERROR', message: 'Please check the highlighted fields.', fieldErrors })
  }
  if (detail && typeof detail === 'object') {
    return new ApiError({ status, code: detail.code ?? null, message: detail.message || fallbackMessage(status) })
  }
  return new ApiError({ status, message: fallbackMessage(status) })
}

let unauthorizedHandler = null

/** Called when an authenticated request gets HTTP 401 (expired or invalid token). */
export function setUnauthorizedHandler(handler) {
  unauthorizedHandler = handler
}

function buildUrl(path, query) {
  const url = `${API_BASE_URL}${path}`
  if (!query) return url
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== null && value !== '') params.append(key, String(value))
  }
  const text = params.toString()
  return text ? `${url}?${text}` : url
}

async function send(path, { method = 'GET', body, token, query, signal, accept = 'application/json' }) {
  const headers = { Accept: accept }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (token) headers.Authorization = `Bearer ${token}`
  let response
  try {
    response = await fetch(buildUrl(path, query), {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal,
    })
  } catch (error) {
    if (error?.name === 'AbortError') throw error
    throw new ApiError({ status: 0, code: 'NETWORK_ERROR', message: NETWORK_MESSAGE })
  }
  if (!response.ok) {
    let parsed = null
    try {
      parsed = await response.json()
    } catch {
      parsed = null
    }
    const error = errorFromResponse(response.status, parsed)
    // Only a request that carried a token can mean "session expired"; a failed
    // sign-in is also 401 but must stay on the form.
    if (response.status === 401 && token && unauthorizedHandler) unauthorizedHandler()
    throw error
  }
  return response
}

/** JSON request. Resolves to the parsed body, or null for HTTP 204. */
export async function request(path, options = {}) {
  const response = await send(path, options)
  if (response.status === 204) return null
  try {
    return await response.json()
  } catch {
    throw new ApiError({ status: response.status, message: 'The server sent an unreadable reply.' })
  }
}

function parseSseBlock(block) {
  const event = { event: 'message', id: null, data: '' }
  const data = []
  for (const line of block.split('\n')) {
    if (!line || line.startsWith(':')) continue
    const colon = line.indexOf(':')
    const field = colon === -1 ? line : line.slice(0, colon)
    let value = colon === -1 ? '' : line.slice(colon + 1)
    if (value.startsWith(' ')) value = value.slice(1)
    if (field === 'event') event.event = value
    else if (field === 'id') event.id = value
    else if (field === 'data') data.push(value)
  }
  if (data.length === 0) return null
  event.data = data.join('\n')
  try {
    event.data = JSON.parse(event.data)
  } catch {
    // Leave non-JSON data as text.
  }
  return event
}

/**
 * Read a server-sent event stream with fetch, so the bearer token travels in the
 * Authorization header (EventSource cannot send headers, and tokens must not go
 * in URLs). Resolves when the server ends the stream; abort with `signal`.
 *
 * @param {string} path
 * @param {{token: string, signal?: AbortSignal, onEvent: (event: {event: string, id: string|null, data: any}) => void, method?: string, body?: any}} options
 */
export async function streamEvents(path, { token, signal, onEvent, method = 'GET', body }) {
  const response = await send(path, { method, body, token, signal, accept: 'text/event-stream' })
  if (!response.body) throw new ApiError({ status: response.status, message: 'Live updates are not supported here.' })
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  try {
    for (;;) {
      const { value, done } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true }).replace(/\r\n?/g, '\n')
      let boundary = buffer.indexOf('\n\n')
      while (boundary !== -1) {
        const parsed = parseSseBlock(buffer.slice(0, boundary))
        buffer = buffer.slice(boundary + 2)
        if (parsed) onEvent(parsed)
        boundary = buffer.indexOf('\n\n')
      }
    }
  } catch (error) {
    if (error?.name === 'AbortError') throw error
    throw new ApiError({ status: 0, code: 'NETWORK_ERROR', message: 'Live updates were interrupted.' })
  } finally {
    reader.releaseLock()
  }
}
