import { rupees } from '../format.js'

/** Hard limits set by a request in chat (CartRead fields). Empty when none. */
export function requestLimits(cart) {
  if (!cart) return []
  const limits = []
  if (cart.budget_limit !== null && cart.budget_source === 'request') limits.push(`Max ${rupees(cart.budget_limit)}`)
  if (cart.eta_limit_minutes !== null) limits.push(`Max ${cart.eta_limit_minutes} min`)
  return limits
}
