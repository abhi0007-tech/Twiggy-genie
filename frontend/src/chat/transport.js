import { chatApi } from '../api/endpoints.js'

/**
 * One Genie turn as a stream of events, yielded one at a time.
 *
 * Today this calls the JSON endpoint POST /api/chat and yields its `events` in
 * order (conversation, tool_call, tool_result, text, approval_request, ..., final).
 * A streaming endpoint can replace the body of this function later; callers only
 * see events and need no change.
 *
 * @param {string} token
 * @param {string} message
 * @param {string|null} conversationId  null starts a new conversation
 * @returns {AsyncGenerator<import('../api/contract.js').ChatEvent>}
 */
export async function* chatTurn(token, message, conversationId) {
  const response = await chatApi.send(token, message, conversationId)
  for (const event of response.events ?? []) yield event
}
