import { createContext, useContext } from 'react'

export const CartContext = createContext(null)

/**
 * The one shared cart. Every view (cart panel, later search and chat) reads it
 * here and changes it only through these server calls.
 *
 * @returns {{status: 'loading'|'ready'|'needs-profile'|'error', cart: object|null, missing: string|null,
 *   error: Error|null, pending: {dishId: string, action: string}|null, actionError: {code: string|null, message: string}|null,
 *   refresh: () => Promise<void>, add: (dishId: string, quantity?: number) => Promise<boolean>,
 *   setQuantity: (dishId: string, quantity: number) => Promise<boolean>, remove: (dishId: string) => Promise<boolean>,
 *   clearActionError: () => void}}
 */
export function useCart() {
  const value = useContext(CartContext)
  if (!value) throw new Error('useCart must be used inside <CartProvider>.')
  return value
}
