import { useCallback, useEffect, useRef, useState } from 'react'
import { chatApi, conversationsApi } from '../api/endpoints.js'
import { useAuth } from '../auth/context.js'
import { useCart } from '../cart/context.js'
import { afterPanelChange, nextActiveApproval, resultMessages } from './approval.js'
import { chatErrorMessage } from './errors.js'
import { reviewErrorMessage, runReview } from './review.js'
import { applyEvent, changesCart, finishTurn, newTurn } from './events.js'
import { chatTurn } from './transport.js'

let nextId = 0
const id = () => `m${++nextId}`

/**
 * The conversation on screen. Keeps conversation_id so follow-ups continue the
 * same server conversation. One request at a time (send, Confirm or Decline);
 * nothing is retried on its own. `addressId` (the address the header shows) is
 * sent with every turn.
 *
 * Leaving the page mid-turn only stops reading: the server still finishes the
 * turn, and the cart is fetched again when the workspace opens.
 */
export default function useChat({ addressId = null } = {}) {
  const { token } = useAuth()
  const { refresh: refreshCart, subscribe: onCartPanelChange } = useCart()
  const [messages, setMessages] = useState([])
  const [conversationId, setConversationId] = useState(null)
  const [activeApproval, setActiveApproval] = useState(null)
  const [running, setRunning] = useState(false)
  const [deciding, setDeciding] = useState(null) // 'approve' | 'decline' | 'review' | null
  // The newest order placed from this chat, for the tracking panel: {orderId, key}.
  const [placedOrder, setPlacedOrder] = useState(null)
  const notePlaced = useCallback((events) => {
    const placed = events.findLast((event) => event.type === 'order_placed' && event.order_id)
    if (placed) setPlacedOrder({ orderId: placed.order_id, key: id() })
  }, [])
  const busy = useRef(false)
  const reading = useRef(null)
  const active = useRef(null)

  useEffect(() => () => reading.current?.abort(), [])
  useEffect(() => {
    active.current = activeApproval
  }, [activeApproval])

  // A successful change in the cart panel voids the open card on the server: close it here too.
  useEffect(
    () =>
      onCartPanelChange((result) => {
        const { note } = afterPanelChange(active.current, result)
        if (!note) return
        active.current = null
        setActiveApproval(null)
        setMessages((list) => [...list, { id: id(), role: 'notice', tone: 'warning', text: note }])
      }),
    [onCartPanelChange],
  )

  const send = useCallback(
    async (text) => {
      // A ref, not state: Enter pressed twice quickly must not send twice.
      if (busy.current) return false
      busy.current = true
      setRunning(true)
      const replyId = id()
      const startsNewChat = conversationId === null
      const seen = []
      let cartChanged = false
      const update = (change) =>
        setMessages((list) => list.map((item) => (item.id === replyId ? { ...item, turn: change(item.turn) } : item)))
      setMessages((list) => [...list, { id: id(), role: 'user', text }, { id: replyId, role: 'genie', turn: newTurn() }])
      const controller = new AbortController()
      reading.current = controller

      try {
        for await (const event of chatTurn(token, text, conversationId, { addressId, signal: controller.signal })) {
          if ((event.type === 'conversation' || event.type === 'final') && event.conversation_id) {
            setConversationId(event.conversation_id)
          }
          seen.push(event)
          update((turn) => applyEvent(turn, event))
          if (changesCart(event)) {
            cartChanged = true
            refreshCart()
          }
        }
        update((turn) => finishTurn(turn))
        notePlaced(seen)
        // An exact "yes" typed in chat can also resolve the card; a cart change voids it.
        setActiveApproval((current) => nextActiveApproval(current, seen, { cartChanged }))
        // A new chat drops the cart's request limits on the server: show that.
        if (startsNewChat) refreshCart()
        return true
      } catch (error) {
        // The page is gone (unmounted): nothing left to show.
        if (controller.signal.aborted) return false
        update((turn) => finishTurn(turn, chatErrorMessage(error)))
        // Part of the turn may have run; show the server's cart as it is now.
        refreshCart()
        return false
      } finally {
        if (reading.current === controller) reading.current = null
        busy.current = false
        setRunning(false)
      }
    },
    [token, conversationId, addressId, refreshCart, notePlaced],
  )

  /**
   * Show an /approve, /decline or /review response. Shown in the timeline only:
   * the server keeps the conversation, and nothing here is stored as chat history.
   * A review's reply is the server's own fixed sentence, shown above its card.
   */
  const showResponse = useCallback((response, { replyAsText = false } = {}) => {
    const events = response.events ?? []
    const notices = resultMessages(events, response.reply).map((notice) => ({ id: id(), role: 'notice', ...notice }))
    // A fresh preview (a review, or after expiry or a cart change) arrives as a new approval_request.
    const fresh = events.filter((event) => event.type === 'approval_request')
    const shown = replyAsText && response.reply ? [{ type: 'text', content: response.reply }, ...events] : events
    const freshTurn = fresh.length ? [{ id: id(), role: 'genie', turn: finishTurn(shown.reduce(applyEvent, newTurn())) }] : []
    setMessages((list) => [...list, ...notices, ...freshTurn])
    // The fresh turn holds the same event objects, so the new card is found by identity.
    setActiveApproval(nextActiveApproval(null, events))
    notePlaced(events)
  }, [notePlaced])

  /** Confirm or Decline: runs only the server's stored pending approval for this conversation. */
  const decide = useCallback(
    async (kind, acknowledgeWarnings = false) => {
      if (busy.current || !conversationId) return
      busy.current = true
      setDeciding(kind)
      try {
        const response =
          kind === 'approve'
            ? await chatApi.approve(token, conversationId, acknowledgeWarnings)
            : await chatApi.decline(token, conversationId)
        showResponse(response)
      } catch (error) {
        // The card stays: the server's approval is single use, so pressing again can never order twice.
        const text =
          error?.code === 'NETWORK_ERROR' && kind === 'approve'
            ? "Couldn't reach Genie, so it's not certain whether this went through. Check your cart before pressing Confirm again."
            : chatErrorMessage(error)
        setMessages((list) => [...list, { id: id(), role: 'notice', tone: 'error', text }])
      } finally {
        refreshCart()
        busy.current = false
        setDeciding(null)
      }
    },
    [token, conversationId, refreshCart, showResponse],
  )

  /**
   * The cart's Review order button: the server previews the cart (no model) and its
   * approval card appears here. Without a conversation yet, one is created first and
   * kept, so later messages continue it.
   */
  const review = useCallback(async () => {
    if (busy.current) return
    busy.current = true
    setDeciding('review')
    try {
      const { response } = await runReview({
        conversationId,
        create: () => conversationsApi.create(token),
        review: (conversation) => chatApi.review(token, conversation, addressId),
        adopt: setConversationId,
      })
      showResponse(response, { replyAsText: true })
    } catch (error) {
      setMessages((list) => [...list, { id: id(), role: 'notice', tone: 'error', text: reviewErrorMessage(error) }])
    } finally {
      busy.current = false
      setDeciding(null)
    }
  }, [token, conversationId, addressId, showResponse])

  const approve = useCallback((acknowledgeWarnings) => decide('approve', acknowledgeWarnings), [decide])
  const decline = useCallback(() => decide('decline'), [decide])

  /** Forget this conversation; the next message starts a new one. */
  const reset = useCallback(() => {
    if (busy.current) return
    setMessages([])
    setConversationId(null)
    setActiveApproval(null)
  }, [])

  return {
    messages, conversationId, running: running || deciding !== null, deciding, activeApproval, placedOrder, send, approve, decline, review, reset,
  }
}
