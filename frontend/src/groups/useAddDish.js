import { useCart } from '../cart/context.js'
import { addDish } from '../search/logic.js'
import { useGroupOrder } from './context.js'
import { addTarget } from './logic.js'

/**
 * The Add button's action for search results and Picks: the group order while
 * "Adding to: Group" is on in an open group, otherwise the user's own cart through
 * the existing add flow. Both resolve to {ok, text, setup?, skipped?}. A dish the
 * server has refused for the group's food rules reads as blocked while adding to it.
 */
export default function useAddDish() {
  const cart = useCart()
  const group = useGroupOrder()
  const where = addTarget({ group: group.group, target: group.target })
  return {
    where,
    busy: cart.pending !== null || group.pending !== null,
    isAdding: (dishId) => (where === 'group' ? group.pendingDish === dishId : cart.pending?.dishId === dishId),
    add: (dishId) => (where === 'group' ? group.addDish(dishId) : addDish(dishId, cart)),
    // The group's refusal code for this dish, or null: only while adding to the group.
    blocked: (dishId) => (where === 'group' ? (group.blockedReason?.(dishId) ?? null) : null),
  }
}
