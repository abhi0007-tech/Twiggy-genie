// How /api/chat events (backend/agent/graph.py run_turn and backend/approval/flow.py)
// change one Genie turn on screen. Pure functions: no React, no network.

/** Human labels for the model's tools; the tool name is shown as well, smaller. */
export const TOOL_LABELS = {
  search_restaurants: 'Searched for dishes',
  get_menu: 'Read a menu',
  view_cart: 'Checked your cart',
  add_to_cart: 'Added to your cart',
  update_cart_item: 'Changed a quantity',
  remove_from_cart: 'Removed from your cart',
  replace_cart_item: 'Swapped a dish',
  preview_order: 'Prepared an order preview',
  track_order: 'Checked an order',
  list_orders: 'Looked up your orders',
  get_user_profile: 'Read your preferences',
  tighten_limit: 'Tightened a limit',
  ask_user_approval: 'Asked for your approval',
  add_chat_allergy: 'Noted an allergy',
}

/** graph.py CART_CHANGING_TOOLS: after one of these succeeds, the cart is read again. */
export const CART_CHANGING_TOOLS = new Set([
  'add_to_cart', 'update_cart_item', 'remove_from_cart', 'replace_cart_item', 'tighten_limit', 'add_chat_allergy',
])

export function toolLabel(name) {
  return TOOL_LABELS[name] ?? 'Used a tool'
}

export function newTurn() {
  return { status: 'running', trace: [], text: '', cards: [], outcomes: [], error: null }
}

/** True when the server's cart may have changed because of this event. */
export function changesCart(event) {
  if (event.type === 'tool_result') return event.status !== 'error' && CART_CHANGING_TOOLS.has(event.name)
  return event.type === 'action_done' || event.type === 'order_placed'
}

/**
 * Apply one event to a turn and return the new turn. Only server-sent fields are
 * kept: the tool trace holds name, status and the server's short summary, never
 * tool arguments.
 */
export function applyEvent(turn, event) {
  switch (event.type) {
    case 'tool_call':
      return {
        ...turn,
        trace: [...turn.trace, { id: turn.trace.length, name: event.name, status: 'pending', summary: null }],
      }
    case 'tool_result': {
      const status = event.status === 'error' ? 'error' : 'success'
      const index = turn.trace.findIndex((step) => step.status === 'pending' && step.name === event.name)
      const trace =
        index === -1
          ? [...turn.trace, { id: turn.trace.length, name: event.name, status, summary: event.summary ?? null }]
          : turn.trace.map((step, i) => (i === index ? { ...step, status, summary: event.summary ?? null } : step))
      return { ...turn, trace }
    }
    case 'text':
    case 'final':
      return { ...turn, text: typeof event.content === 'string' ? event.content : turn.text }
    case 'approval_request':
      return { ...turn, cards: [...turn.cards, { kind: 'approval', event }] }
    case 'warnings':
      return { ...turn, cards: [...turn.cards, { kind: 'warnings', lines: event.lines ?? [], codes: event.codes ?? [] }] }
    case 'order_placed':
    case 'action_done':
    case 'action_failed':
    case 'approval_invalid':
    case 'declined':
    case 'offer':
      // The reply text already explains these; kept for the confirmation and tracking stages.
      return { ...turn, outcomes: [...turn.outcomes, event] }
    default:
      return turn
  }
}

/** End a turn: steps still waiting for a result are marked as not finished. */
export function finishTurn(turn, error = null) {
  return {
    ...turn,
    status: error ? 'error' : 'done',
    error,
    trace: turn.trace.map((step) => (step.status === 'pending' ? { ...step, status: 'interrupted' } : step)),
  }
}
