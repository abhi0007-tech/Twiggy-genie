import { createContext, useContext } from 'react'

export const GroupContext = createContext(null)

const OUTSIDE = {
  status: 'none', group: null, notice: null, pollNote: null, pending: null, pendingDish: null, target: 'cart',
  setTarget: () => {}, clearNotice: () => {}, retry: () => {},
}

/**
 * The signed-in user's group order. Outside a <GroupProvider> it reads as "not in a
 * group", so the Add buttons keep adding to the user's own cart.
 *
 * @returns {{status: 'loading'|'error'|'none'|'open', group: object|null, notice: object|null, pollNote: string|null,
 *   pending: string|null, pendingDish: string|null, target: 'group'|'cart', setTarget: (target: string) => void,
 *   start?: Function, join?: Function, setQuantity?: Function, addDish?: Function, leave?: Function, close?: Function,
 *   move?: Function, clearNotice: () => void, retry: () => void}}
 */
export function useGroupOrder() {
  return useContext(GroupContext) ?? OUTSIDE
}
