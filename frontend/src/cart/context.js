import { createContext, useContext } from 'react'

export const CartContext = createContext(null)

/**
 * The one shared cart. Every view (cart panel, later search and chat) reads it
 * here and changes it only through these server calls.
 *
 * @typedef {{ok: boolean, skipped?: boolean, code?: string|null, status?: number|null, message?: string}} ChangeResult
 * @returns {{status: 'loading'|'ready'|'needs-profile'|'error', cart: object|null, missing: string|null,
 *   error: Error|null, pending: {dishId: string, action: string}|null, actionError: {code: string|null, message: string}|null,
 *   refresh: () => Promise<void>, subscribe: (listener: (result: ChangeResult) => void) => () => void, add: (dishId: string, quantity?: number, options?: {quiet?: boolean}) => Promise<ChangeResult>,
 *   setQuantity: (dishId: string, quantity: number) => Promise<ChangeResult>, remove: (dishId: string) => Promise<ChangeResult>,
 *   clearActionError: () => void}}
 */
export function useCart() {
  const value = useContext(CartContext)
  if (!value) throw new Error('useCart must be used inside <CartProvider>.')
  return value
}
