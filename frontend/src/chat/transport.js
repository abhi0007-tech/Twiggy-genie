import { chatApi } from '../api/endpoints.js'
import { turnEvents } from './stream.js'

/**
 * One Genie turn as a stream of events, yielded as the server sends them
 * (POST /api/chat/stream): conversation, tool_call, tool_result, text,
 * approval_request, ..., final. Text comes as whole messages, never token by token.
 *
 * Throws an ApiError for HTTP errors before the stream starts, for an `error`
 * event, and with code NETWORK_ERROR when the stream breaks or ends without `done`.
 *
 * @param {string} token
 * @param {string} message
 * @param {string|null} conversationId  null starts a new conversation
 * @param {{addressId?: string|null, signal?: AbortSignal}} [options]
 * @returns {AsyncGenerator<import('../api/contract.js').ChatEvent>}
 */
export function chatTurn(token, message, conversationId, { addressId = null, signal } = {}) {
  return turnEvents(chatApi.stream(token, { message, conversationId, addressId }, { signal }))
}
