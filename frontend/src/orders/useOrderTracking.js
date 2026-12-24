import { useCallback, useEffect, useRef, useState } from 'react'
import { ordersApi } from '../api/endpoints.js'
import { useAuth } from '../auth/context.js'
import { cancelOrder, followOrder, resumeActiveOrder } from './follow.js'
import { cancelErrorMessage, isTerminal, newerOrder } from './tracking.js'

/**
 * The order shown in the tracking panel. When the workspace opens it resumes the
 * newest active order; `placed` ({orderId, key}) switches to an order chat just
 * placed. Statuses only come from the server (the events stream, or GET
 * /api/orders/{id} after a drop). Cancel is this user's button only; chat has no
 * way to cancel.
 *
 * phase: 'loading' | 'live' | 'reconnecting' | 'stalled' | 'ended' | null
 */
export default function useOrderTracking({ placed = null } = {}) {
  const { token } = useAuth()
  const [order, setOrder] = useState(null)
  const [phase, setPhase] = useState(null)
  const [cancelling, setCancelling] = useState(false)
  const [notice, setNotice] = useState(null)
  const following = useRef(null)
  const cancelBusy = useRef(false)

  const stop = useCallback(() => {
    following.current?.abort()
    following.current = null
  }, [])

  const follow = useCallback(
    (start) => {
      stop()
      const controller = new AbortController()
      following.current = controller
      setOrder((current) => (current?.id === start.id ? newerOrder(current, start) : start))
      followOrder({
        order: start,
        open: (signal) => ordersApi.statusEvents(token, start.id, { signal }),
        fetchOrder: (signal) => ordersApi.get(token, start.id, { signal }),
        onOrder: (next) => setOrder((current) => newerOrder(current, next)),
        onPhase: (next) => setPhase(next),
        signal: controller.signal,
      })
        // Anything unexpected while following stops live updates and offers a retry.
        .catch(() => 'gave-up')
        .then((reason) => {
          if (following.current !== controller) return
          following.current = null
          if (reason === 'terminal') setPhase('ended')
          else if (reason === 'gave-up' || reason === 'not-found') setPhase('stalled')
          // 'unauthorized': the session is already cleared; 'aborted': replaced or unmounted.
        })
    },
    [token, stop],
  )

  // Resume after a reload: the newest active order, if any.
  useEffect(() => {
    let current = true
    resumeActiveOrder({ listActive: () => ordersApi.list(token, { active: true }) }).then(
      // An order placed meanwhile wins over the resumed one.
      (found) => current && found && !following.current && follow(found),
      () => {}, // No active order can be shown; the cart panel stays as it is.
    )
    return () => {
      current = false
      stop()
    }
  }, [token, follow, stop])

  // An order chat just placed (order_placed): fetch its full view and follow it.
  useEffect(() => {
    if (!placed?.orderId) return undefined
    let current = true
    setNotice(null)
    setPhase('loading')
    ordersApi.get(token, placed.orderId).then(
      (detail) => current && follow(detail),
      () => current && setPhase('stalled'),
    )
    return () => {
      current = false
    }
  }, [token, placed, follow])

  /** Try live updates again after they stopped. */
  const retry = useCallback(async () => {
    if (!order) return
    setPhase('loading')
    try {
      follow(await ordersApi.get(token, order.id))
    } catch {
      setPhase('stalled')
    }
  }, [token, order, follow])

  const cancel = useCallback(async () => {
    if (!order || cancelBusy.current) return
    cancelBusy.current = true
    setCancelling(true)
    setNotice(null)
    const id = order.id
    try {
      const result = await cancelOrder({ cancel: () => ordersApi.cancel(token, id), fetchOrder: () => ordersApi.get(token, id) })
      if (result.order) setOrder((current) => newerOrder(current, result.order))
      if (result.error) setNotice({ tone: 'error', text: cancelErrorMessage(result.error) })
      else setNotice({ tone: 'info', text: 'Your order is cancelled.' })
      if (result.order && isTerminal(result.order.status)) {
        stop()
        setPhase('ended')
      }
    } finally {
      cancelBusy.current = false
      setCancelling(false)
    }
  }, [token, order, stop])

  /** Hide a finished order's summary. */
  const dismiss = useCallback(() => {
    if (order && !isTerminal(order.status)) return
    stop()
    setOrder(null)
    setPhase(null)
    setNotice(null)
  }, [order, stop])

  return { order, phase, cancelling, notice, cancel, retry, dismiss }
}
