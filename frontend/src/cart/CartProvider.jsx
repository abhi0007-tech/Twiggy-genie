import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { ApiError } from '../api/client.js'
import { cartApi } from '../api/endpoints.js'
import { plainMessage } from '../api/messages.js'
import { useAuth } from '../auth/context.js'
import { CartContext } from './context.js'

const SETUP_CODES = new Set(['PROFILE_REQUIRED', 'ADDRESS_REQUIRED'])

/**
 * Holds the server's cart and nothing else: every change is a request, and the
 * response replaces the local copy. One change runs at a time; a failed change
 * keeps the last good cart and reports the backend's code and message.
 */
export default function CartProvider({ children }) {
  const { token } = useAuth()
  const [state, setState] = useState({ status: 'loading', cart: null, missing: null, error: null })
  const [pending, setPending] = useState(null)
  const [actionError, setActionError] = useState(null)
  const busy = useRef(false)
  // Each request takes a number; only the newest response may replace the cart, so a
  // slow older reply never overwrites a newer one.
  const sequence = useRef(0)
  // Told the result of every change made here (the cart panel), so chat can void its card.
  const listeners = useRef(new Set())

  const subscribe = useCallback((listener) => {
    listeners.current.add(listener)
    return () => listeners.current.delete(listener)
  }, [])

  const apply = useCallback((cart) => setState({ status: 'ready', cart, missing: null, error: null }), [])

  const failed = useCallback((error) => {
    if (error instanceof ApiError && SETUP_CODES.has(error.code)) {
      setState({ status: 'needs-profile', cart: null, missing: error.code, error: null })
      return true
    }
    return false
  }, [])

  const refresh = useCallback(async () => {
    const mine = ++sequence.current
    // A retry after a failed load shows loading, so the Retry button can't be pressed twice.
    setState((previous) => (previous.status === 'error' ? { ...previous, status: 'loading' } : previous))
    try {
      const cart = await cartApi.get(token)
      if (mine === sequence.current) apply(cart)
    } catch (error) {
      if (mine !== sequence.current || failed(error)) return
      setState((previous) => ({ ...previous, status: previous.cart ? 'ready' : 'error', error }))
    }
  }, [token, apply, failed])

  useEffect(() => {
    const mine = ++sequence.current
    let current = true
    const latest = () => current && mine === sequence.current
    cartApi.get(token).then(
      (cart) => latest() && apply(cart),
      (error) => latest() && !failed(error) && setState({ status: 'error', cart: null, missing: null, error }),
    )
    return () => {
      current = false
    }
  }, [token, apply, failed])

  /**
   * Run one cart change. Resolves to {ok: true}, {ok: false, skipped: true} when
   * another change is still running, or {ok: false, code, message} with the
   * backend's code. `quiet` keeps the error out of the cart panel (the caller shows it).
   */
  const change = useCallback(
    async (action, dishId, call, { quiet = false } = {}) => {
      // A ref, not state: a fast double click must not send two requests.
      if (busy.current) return { ok: false, skipped: true }
      busy.current = true
      setPending({ dishId, action })
      setActionError(null)
      const mine = ++sequence.current
      let result
      try {
        const cart = await call()
        if (mine === sequence.current) apply(cart)
        result = { ok: true }
        return result
      } catch (error) {
        result = {
          ok: false,
          code: error instanceof ApiError ? error.code : null,
          status: error instanceof ApiError ? error.status : null,
          message: plainMessage(error, 'The cart could not be updated. Please try again.'),
        }
        if (!failed(error)) {
          if (!quiet) setActionError({ code: result.code, message: result.message })
          // The cart may have changed elsewhere (for example in chat): show the server's copy.
          if (result.code === 'CART_ITEM_NOT_FOUND') await refresh()
        }
        return result
      } finally {
        busy.current = false
        setPending(null)
        for (const listener of listeners.current) listener(result)
      }
    },
    [apply, failed, refresh],
  )

  const value = useMemo(
    () => ({
      ...state,
      pending,
      actionError,
      refresh,
      subscribe,
      add: (dishId, quantity = 1, options) => change('add', dishId, () => cartApi.add(token, dishId, quantity), options),
      setQuantity: (dishId, quantity) => change('quantity', dishId, () => cartApi.setQuantity(token, dishId, quantity)),
      remove: (dishId) => change('remove', dishId, () => cartApi.remove(token, dishId)),
      clearActionError: () => setActionError(null),
    }),
    [state, pending, actionError, refresh, subscribe, change, token],
  )

  return <CartContext.Provider value={value}>{children}</CartContext.Provider>
}
