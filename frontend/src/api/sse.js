// Server-sent events read from a fetch body. Pure: no config, no network calls.

function parseBlock(block) {
  const event = { event: 'message', id: null, data: '' }
  const data = []
  for (const line of block.split('\n')) {
    // Empty lines and comments (": heartbeat") carry no event.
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
 * Yield each event of a text/event-stream body as {event, id, data}, with JSON data
 * parsed. An event split across network chunks is joined first. Stopping early
 * (break or return) cancels the body.
 *
 * @param {ReadableStream<Uint8Array>} body
 * @returns {AsyncGenerator<{event: string, id: string|null, data: any}>}
 */
export async function* readSse(body) {
  const reader = body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let ended = false
  try {
    for (;;) {
      const { value, done } = await reader.read()
      if (done) {
        ended = true
        break
      }
      buffer += decoder.decode(value, { stream: true }).replace(/\r\n?/g, '\n')
      let boundary = buffer.indexOf('\n\n')
      while (boundary !== -1) {
        const parsed = parseBlock(buffer.slice(0, boundary))
        buffer = buffer.slice(boundary + 2)
        if (parsed) yield parsed
        boundary = buffer.indexOf('\n\n')
      }
    }
  } finally {
    if (!ended) reader.cancel().catch(() => {})
    reader.releaseLock()
  }
}
