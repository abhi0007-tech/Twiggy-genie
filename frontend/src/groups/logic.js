// Group order logic. Pure: no React, no network, no DOM. Every rule is the server's
// (backend/services/groups.py); this only reads its replies and words its codes.
import { plainMessage } from '../api/messages.js'
import { addErrorMessage } from '../search/logic.js'

export const POLL_MS = 4000
export const MAX_POLL_MS = 30000
export const MAX_LINE_QUANTITY = 20

/** Plain words for every code GroupService and the routes can send. */
export const GROUP_ERRORS = {
  GROUP_NOT_FOUND: 'No open group order matches that code. Check the code and try again.',
  GROUP_NOT_OPEN: 'This group order has ended, so it can’t be changed.',
  ALREADY_IN_GROUP: 'You are already in an open group order. Leave or close it first.',
  NOT_GROUP_HOST: 'Only the host can do that.',
  HOST_CANNOT_LEAVE: 'As the host you can’t leave. Close the group order instead.',
  CART_NOT_EMPTY: 'Empty your cart first, then move the group order into it.',
  GROUP_EMPTY: 'The group order has no dishes yet.',
  GROUP_ITEM_NOT_FOUND: 'That dish isn’t one of yours in this group order.',
  INVALID_QUANTITY: `Each of your dishes can be 1 to ${MAX_LINE_QUANTITY} in a group order.`,
  DISH_NOT_FOUND: 'This dish is no longer available.',
  RESTAURANT_MISMATCH: 'The group order already has dishes from another restaurant. A group order holds one restaurant at a time.',
  RESTAURANT_CLOSED: 'This restaurant is closed right now, so it can’t take orders.',
  CITY_MISMATCH: 'This restaurant is outside the host’s delivery city.',
  DIET_VIOLATION: 'This dish doesn’t fit the diet of someone in the group.',
  ALLERGEN_VIOLATION: 'This dish lists an allergen someone in the group avoids.',
  PROFILE_REQUIRED: 'Save your food preferences before starting or joining a group order.',
  ADDRESS_REQUIRED: 'The host needs a saved delivery address. Add one in your profile first.',
  NETWORK_ERROR: "Couldn't reach Twiggy Genie. Check your connection and try again.",
}

/** Codes where the fix is on the profile page. */
export const SETUP_CODES = new Set(['PROFILE_REQUIRED', 'ADDRESS_REQUIRED'])

/** A failed group request in plain words: our wording for known codes, else the server's message. */
export function groupErrorMessage(error) {
  const code = error?.code ?? null
  if (code && GROUP_ERRORS[code]) return GROUP_ERRORS[code]
  return plainMessage(error, 'The group order could not be updated. Please try again.')
}

const BLOCKED_REASONS = {
  DIET_VIOLATION: 'Blocked: doesn’t fit the diet of someone in the group.',
  ALLERGEN_VIOLATION: 'Blocked: lists an allergen someone in the group avoids.',
}

/** Why a line is blocked; blocked lines are skipped when the host moves the order. */
export function blockedText(reason) {
  return BLOCKED_REASONS[reason] ?? 'Blocked by the group’s food rules.'
}

/** Who is in the group. The group's food rules change only when someone joins or leaves. */
export function membersKey(group) {
  return group ? `${group.id}|${group.members.map((member) => member.label).sort().join(',')}` : null
}

/** Remember that the server refused this dish for the group, under the current members. */
export function rememberRefusal(refused, group, dishId, code) {
  if (!BLOCKED_REASONS[code] || !group) return refused
  const key = membersKey(group)
  const dishes = refused?.key === key ? refused.dishes : {}
  return { key, dishes: { ...dishes, [dishId]: code } }
}

/**
 * Why the group order can't take this dish, from what the server has said: a line
 * it shows as blocked, or a refusal while the same members were in the group. Null
 * when the server hasn't said, so the first try still goes to the server.
 */
export function groupBlockReason(group, refused, dishId) {
  if (!isOpen(group)) return null
  for (const member of group.members) {
    const line = member.lines.find((entry) => entry.dish_id === dishId && entry.blocked)
    if (line && BLOCKED_REASONS[line.blocked_reason]) return line.blocked_reason
  }
  return refused?.key === membersKey(group) ? (refused.dishes[dishId] ?? null) : null
}

/** A skipped dish's reason: group rules first, then the cart's own wording. */
export function skipReasonText(reason) {
  if (BLOCKED_REASONS[reason]) return GROUP_ERRORS[reason]
  return addErrorMessage({ code: reason, message: reason ? `Not added (${reason}).` : undefined })
}

/** The member row's name: "You (Guest 2)" for yourself, the label for others. */
export function memberName(member) {
  return member.is_you ? `You (${member.label})` : member.label
}

/** The caller's own member entry, or null. */
export function me(group) {
  return group?.members?.find((member) => member.is_you) ?? null
}

/** How many of this dish the caller has in the group (0 if none). */
export function myQuantity(group, dishId) {
  return me(group)?.lines.find((line) => line.dish_id === dishId)?.quantity ?? 0
}

export const isOpen = (group) => group?.status === 'OPEN'
export const isHost = (group) => me(group)?.is_host === true

/** Why a group the panel showed is no longer open, in plain words. */
export function endedText(group, now = Date.now()) {
  if (!group) return 'This group order has ended.'
  if (group.status === 'MOVED') return 'The host moved this group order into their cart.'
  const expires = Date.parse(group.expires_at ?? '')
  if (Number.isFinite(expires) && expires <= now) return 'This group order has expired.'
  return 'This group order was closed.'
}

/**
 * Where an Add button sends the dish. Group only while in an OPEN group with the
 * toggle on Group; otherwise the user's own cart, as before.
 */
export function addTarget({ group, target }) {
  return isOpen(group) && target === 'group' ? 'group' : 'cart'
}

/** The quantity to send for "add one more" to the group, from the latest group state. */
export function nextQuantity(group, dishId) {
  return myQuantity(group, dishId) + 1
}

/**
 * The outcome of Move to cart. With nothing added the server keeps the group OPEN,
 * so the panel stays; otherwise the group is MOVED and the cart takes over.
 */
export function moveOutcome(result) {
  const added = result?.added ?? []
  const skipped = (result?.skipped ?? []).map((line) => ({ name: line.dish_name, text: skipReasonText(line.reason) }))
  const count = added.reduce((sum, line) => sum + (Number(line.quantity) || 0), 0)
  if (!added.length) {
    return { moved: false, skipped, text: 'Nothing could be moved to your cart. The group order is still open.' }
  }
  const dishes = `${count} ${count === 1 ? 'dish' : 'dishes'}`
  return {
    moved: true,
    skipped,
    text: skipped.length
      ? `Moved ${dishes} to your cart. Some dishes were left out. Review your order when you’re ready.`
      : `Moved ${dishes} to your cart. Review your order when you’re ready.`,
  }
}

/** The wait before the next poll: 4 s, doubled after each failure in a row, at most 30 s. */
export function pollDelay(failures) {
  return Math.min(POLL_MS * 2 ** Math.max(0, failures), MAX_POLL_MS)
}

/**
 * Polls `load()` every 4 s while the page is visible. One request at a time; a
 * failure backs off; a hidden tab pauses until it is visible again. stop() clears
 * the timer and the visibility listener, and results after stop() are dropped.
 *
 * @param {{load: () => Promise<any>, onData: (data: any) => void, onError: (error: any, failures: number) => void,
 *   isVisible?: () => boolean, onVisible?: (listener: () => void) => () => void,
 *   schedule?: (fn: () => void, ms: number) => any, cancel?: (id: any) => void}} options
 */
export function createPoller({
  load,
  onData,
  onError,
  isVisible = () => true,
  onVisible = () => () => {},
  schedule = (fn, ms) => setTimeout(fn, ms),
  cancel = (id) => clearTimeout(id),
}) {
  let timer = null
  let stopped = false
  let running = false
  let failures = 0

  function next(ms) {
    if (stopped) return
    timer = schedule(() => {
      timer = null
      tick()
    }, ms)
  }

  async function tick() {
    if (stopped || running) return
    // A hidden tab waits; the visibility listener starts it again.
    if (!isVisible()) return
    running = true
    try {
      const data = await load()
      if (stopped) return
      failures = 0
      onData(data)
      next(POLL_MS)
    } catch (error) {
      if (stopped) return
      failures += 1
      onError(error, failures)
      next(pollDelay(failures))
    } finally {
      running = false
    }
  }

  const unsubscribe = onVisible(() => {
    if (!stopped && timer === null && !running && isVisible()) tick()
  })
  next(POLL_MS)

  return {
    stop() {
      stopped = true
      if (timer !== null) cancel(timer)
      timer = null
      unsubscribe()
    },
    /** For checks: is a timer waiting? */
    get pending() {
      return timer !== null
    },
  }
}
