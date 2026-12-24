import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { ApiError } from '../api/client.js'
import { cartApi } from '../api/endpoints.js'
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

  const apply = useCallback((cart) => setState({ status: 'ready', cart, missing: null, error: null }), [])

  const failed = useCallback((error) => {
    if (error instanceof ApiError && SETUP_CODES.has(error.code)) {
      setState({ status: 'needs-profile', cart: null, missing: error.code, error: null })
      return true
    }
    return false
  }, [])

  const refresh = useCallback(async () => {
    try {
      apply(await cartApi.get(token))
    } catch (error) {
      if (!failed(error)) setState((previous) => ({ ...previous, status: previous.cart ? 'ready' : 'error', error }))
    }
  }, [token, apply, failed])

  useEffect(() => {
    let current = true
    cartApi.get(token).then(
      (cart) => current && apply(cart),
      (error) => current && !failed(error) && setState({ status: 'error', cart: null, missing: null, error }),
    )
    return () => {
      current = false
    }
  }, [token, apply, failed])

  const change = useCallback(
    async (action, dishId, call) => {
      // A ref, not state: a fast double click must not send two requests.
      if (busy.current) return false
      busy.current = true
      setPending({ dishId, action })
      setActionError(null)
      try {
        apply(await call())
        return true
      } catch (error) {
        if (!failed(error)) {
          setActionError({
            code: error instanceof ApiError ? error.code : null,
            message: error instanceof ApiError ? error.message : 'The cart could not be updated. Please try again.',
          })
          // The cart may have changed elsewhere (for example in chat): show the server's copy.
          if (error instanceof ApiError && error.code === 'CART_ITEM_NOT_FOUND') await refresh()
        }
        return false
      } finally {
        busy.current = false
        setPending(null)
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
      add: (dishId, quantity = 1) => change('add', dishId, () => cartApi.add(token, dishId, quantity)),
      setQuantity: (dishId, quantity) => change('quantity', dishId, () => cartApi.setQuantity(token, dishId, quantity)),
      remove: (dishId) => change('remove', dishId, () => cartApi.remove(token, dishId)),
      clearActionError: () => setActionError(null),
    }),
    [state, pending, actionError, refresh, change, token],
  )

  return <CartContext.Provider value={value}>{children}</CartContext.Provider>
}
