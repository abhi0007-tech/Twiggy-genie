import { useCallback, useRef, useState } from 'react'
import { chatApi } from '../api/endpoints.js'
import { useAuth } from '../auth/context.js'
import { useCart } from '../cart/context.js'
import { nextActiveApproval, resultMessages } from './approval.js'
import { chatErrorMessage } from './errors.js'
import { applyEvent, changesCart, finishTurn, newTurn } from './events.js'
import { chatTurn } from './transport.js'

let nextId = 0
const id = () => `m${++nextId}`

/**
 * The conversation on screen. Keeps conversation_id so follow-ups continue the
 * same server conversation. One request at a time (send, Confirm or Decline);
 * nothing is retried on its own.
 */
export default function useChat() {
  const { token } = useAuth()
  const { refresh: refreshCart } = useCart()
  const [messages, setMessages] = useState([])
  const [conversationId, setConversationId] = useState(null)
  const [activeApproval, setActiveApproval] = useState(null)
  const [running, setRunning] = useState(false)
  const [deciding, setDeciding] = useState(null) // 'approve' | 'decline' | null
  const busy = useRef(false)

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

      try {
        for await (const event of chatTurn(token, text, conversationId)) {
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
        // An exact "yes" typed in chat can also resolve the card; a cart change voids it.
        setActiveApproval((current) => nextActiveApproval(current, seen, { cartChanged }))
        // A new chat drops the cart's request limits on the server: show that.
        if (startsNewChat) refreshCart()
        return true
      } catch (error) {
        update((turn) => finishTurn(turn, chatErrorMessage(error)))
        // Part of the turn may have run; show the server's cart as it is now.
        refreshCart()
        return false
      } finally {
        busy.current = false
        setRunning(false)
      }
    },
    [token, conversationId, refreshCart],
  )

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
        const events = response.events ?? []
        const notices = resultMessages(events, response.reply).map((notice) => ({ id: id(), role: 'notice', ...notice }))
        // A fresh preview (after expiry or a cart change) arrives as a new approval_request.
        const fresh = events.filter((event) => event.type === 'approval_request')
        const freshTurn = fresh.length
          ? [{ id: id(), role: 'genie', turn: finishTurn(events.reduce(applyEvent, newTurn())) }]
          : []
        setMessages((list) => [...list, ...notices, ...freshTurn])
        // The fresh turn holds the same event objects, so the new card is found by identity.
        setActiveApproval(nextActiveApproval(null, events))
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
    [token, conversationId, refreshCart],
  )

  const approve = useCallback((acknowledgeWarnings) => decide('approve', acknowledgeWarnings), [decide])
  const decline = useCallback(() => decide('decline'), [decide])

  /** Forget this conversation; the next message starts a new one. */
  const reset = useCallback(() => {
    if (busy.current) return
    setMessages([])
    setConversationId(null)
    setActiveApproval(null)
  }, [])

  return { messages, conversationId, running: running || deciding !== null, deciding, activeApproval, send, approve, decline, reset }
}
