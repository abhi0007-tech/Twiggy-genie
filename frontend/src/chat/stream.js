// Turns the /api/chat/stream frames into the chat events the UI already handles.
// Pure: it reads any async iterable of {event, data}, so it is checked without a server.
//
// Frames (backend/api/chat.py): `event: <type>` with the same event object as
// POST /api/chat returned (conversation, tool_call, tool_result, text, approval_request,
// ..., final), then `event: done` {conversation_id, usage}. `event: error` {code, message}
// ends a turn that failed after it started. Heartbeat comments never reach here.
import { ApiError } from '../api/errors.js'
import { asEvent } from '../api/shapes.js'

/**
 * @param {AsyncIterable<{event: string, data: any}>} frames
 * @returns {AsyncGenerator<import('../api/contract.js').ChatEvent>}
 */
export async function* turnEvents(frames) {
  for await (const { event, data } of frames) {
    if (event === 'done') return
    if (event === 'error') {
      const code = typeof data?.code === 'string' ? data.code : 'INTERNAL_ERROR'
      throw new ApiError({
        status: code === 'INTERNAL_ERROR' ? 500 : 503,
        code,
        message: typeof data?.message === 'string' ? data.message : 'Something went wrong.',
      })
    }
    // A frame that is not a chat event is skipped; a known event's fields are cleaned first.
    const cleaned = asEvent(data)
    if (cleaned) yield cleaned
  }
  // The stream closed without `done`: the turn may or may not have finished on the server.
  throw new ApiError({ status: 0, code: 'NETWORK_ERROR', message: 'The reply stream ended early.' })
}
