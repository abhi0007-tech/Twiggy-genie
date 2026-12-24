// Follow one order's live status. No React; the network comes in as functions, so the
// loop can be checked with fake streams.
import { applyStatusEvent, isTerminal, newestActive } from './tracking.js'

/** Waits between reconnects. After the last one fails, the panel stops and offers a retry. */
export const RECONNECT_DELAYS = [1000, 2000, 4000, 8000, 15000]

/** setTimeout that ends early (resolves) when `signal` aborts. */
export function wait(ms, signal) {
  return new Promise((resolve) => {
    if (signal?.aborted) return resolve()
    const timer = setTimeout(done, ms)
    function done() {
      clearTimeout(timer)
      signal?.removeEventListener('abort', done)
      resolve()
    }
    signal?.addEventListener('abort', done, { once: true })
  })
}

const stopReason = (error, signal) => {
  if (signal?.aborted || error?.name === 'AbortError') return 'aborted'
  // The API client has already cleared the session for a 401.
  if (error?.status === 401) return 'unauthorized'
  if (error?.status === 404) return 'not-found'
  return null
}

/**
 * Read GET /api/orders/{id}/events until the order is DELIVERED or CANCELLED. If the
 * stream ends early or fails, wait (RECONNECT_DELAYS), refetch GET /api/orders/{id}
 * and reconnect. The count of failed tries resets only when the order moves on, so a
 * stream that keeps dropping after its replay still hits the cap.
 *
 * @param {{order: object, open: (signal?: AbortSignal) => AsyncIterable<{event: string, data: any}>,
 *   fetchOrder: (signal?: AbortSignal) => Promise<object>, onOrder: (order: object) => void,
 *   onPhase?: (phase: 'live'|'reconnecting', attempt?: number) => void, signal?: AbortSignal,
 *   sleep?: (ms: number, signal?: AbortSignal) => Promise<void>, delays?: number[]}} options
 * @returns {Promise<'terminal'|'aborted'|'unauthorized'|'not-found'|'gave-up'>}
 */
export async function followOrder({ order, open, fetchOrder, onOrder, onPhase = () => {}, signal, sleep = wait, delays = RECONNECT_DELAYS }) {
  let current = order
  let failures = 0
  if (isTerminal(current.status)) return 'terminal'
  for (;;) {
    onPhase('live')
    try {
      for await (const message of open(signal)) {
        if (message.event !== 'status') continue
        const next = applyStatusEvent(current, message.data)
        if (next !== current) {
          if (next.status !== current.status) failures = 0
          current = next
          onOrder(current)
        }
        if (isTerminal(current.status)) return 'terminal'
      }
    } catch (error) {
      const reason = stopReason(error, signal)
      if (reason) return reason
    }
    if (signal?.aborted) return 'aborted'

    // The stream dropped before the order finished.
    failures += 1
    if (failures > delays.length) return 'gave-up'
    onPhase('reconnecting', failures)
    await sleep(delays[failures - 1], signal)
    if (signal?.aborted) return 'aborted'
    try {
      current = await fetchOrder(signal)
      onOrder(current)
      if (isTerminal(current.status)) return 'terminal'
    } catch (error) {
      const reason = stopReason(error, signal)
      if (reason) return reason
      // Otherwise try the stream again after the next wait.
    }
  }
}

/**
 * The Cancel button. Resolves to {order} on success (a repeated cancel that returns
 * 200 is a success too), or {order, error} when the server refuses: for
 * ORDER_NOT_CANCELLABLE (or a lost connection) the order is fetched again so the
 * panel shows its real status.
 */
export async function cancelOrder({ cancel, fetchOrder }) {
  try {
    return { order: await cancel(), error: null }
  } catch (error) {
    if (error?.status === 401) return { order: null, error }
    let order = null
    if (error?.code === 'ORDER_NOT_CANCELLABLE' || error?.code === 'NETWORK_ERROR') {
      try {
        order = await fetchOrder()
      } catch {
        order = null
      }
    }
    return { order, error }
  }
}

/** After a reload: the newest active order, or null when there is none. */
export async function resumeActiveOrder({ listActive }) {
  return newestActive(await listActive())
}
