import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { ApiError } from '../api/client.js'
import { groupsApi } from '../api/endpoints.js'
import { useAuth } from '../auth/context.js'
import { useCart } from '../cart/context.js'
import { GroupContext } from './context.js'
import {
  SETUP_CODES, createPoller, endedText, groupBlockReason, groupErrorMessage, isOpen, moveOutcome, nextQuantity, rememberRefusal,
} from './logic.js'

const ENDED_CODES = new Set(['GROUP_NOT_OPEN', 'GROUP_NOT_FOUND'])

function documentVisible() {
  return typeof document === 'undefined' || document.visibilityState !== 'hidden'
}

function onDocumentVisible(listener) {
  if (typeof document === 'undefined') return () => {}
  const handler = () => {
    if (document.visibilityState !== 'hidden') listener()
  }
  document.addEventListener('visibilitychange', handler)
  return () => document.removeEventListener('visibilitychange', handler)
}

/**
 * Holds the user's open group order, as the server last sent it. Polls it every
 * 4 seconds while the tab is visible. Every change is a request; one runs at a time.
 */
export default function GroupProvider({ children }) {
  const { token } = useAuth()
  const { refresh: refreshCart } = useCart()
  const [state, setState] = useState({ status: 'loading', group: null })
  const [notice, setNotice] = useState(null)
  const [pollNote, setPollNote] = useState(null)
  const [pending, setPending] = useState(null)
  const [target, setTarget] = useState('group')
  // Dishes the server refused for this group's food rules, so their Add buttons can say why.
  const [refused, setRefused] = useState(null)
  const busy = useRef(false)
  const latest = useRef(null)
  const [attempt, setAttempt] = useState(0)

  const show = useCallback((group) => {
    latest.current = group
    setState({ status: 'open', group })
  }, [])

  const ended = useCallback((group, text) => {
    latest.current = null
    setState({ status: 'none', group: null })
    setPollNote(null)
    setTarget('group')
    setNotice({ text: text ?? endedText(group), skipped: [] })
  }, [])

  // Is there an open group already (for example after a reload)?
  useEffect(() => {
    const controller = new AbortController()
    groupsApi.current(token, { signal: controller.signal }).then(
      (group) => {
        if (group && isOpen(group)) show(group)
        else setState({ status: 'none', group: null })
      },
      () => {
        if (!controller.signal.aborted) setState({ status: 'error', group: null })
      },
    )
    return () => controller.abort()
  }, [token, show, attempt])

  const groupId = state.status === 'open' ? state.group.id : null

  useEffect(() => {
    if (!groupId) return undefined
    const poller = createPoller({
      load: () => groupsApi.get(token, groupId),
      onData: (group) => {
        setPollNote(null)
        if (isOpen(group)) show(group)
        else ended(group)
      },
      onError: (error) => {
        if (error instanceof ApiError && error.status === 404) ended(latest.current, 'This group order is no longer available.')
        else setPollNote('Couldn’t refresh the group order. Trying again…')
      },
      isVisible: documentVisible,
      onVisible: onDocumentVisible,
    })
    return () => poller.stop()
  }, [token, groupId, show, ended])

  /** Run one change. Resolves to {ok, text?, setup?, skipped?}. */
  const run = useCallback(
    async (name, call, { dishId = null } = {}) => {
      if (busy.current) return { ok: false, skipped: true }
      busy.current = true
      setPending({ name, dishId })
      try {
        return await call()
      } catch (error) {
        const code = error instanceof ApiError ? error.code : null
        if (ENDED_CODES.has(code) && latest.current) {
          // The group ended while the panel was open: read it once more and show why.
          try {
            const group = await groupsApi.get(token, latest.current.id)
            if (!isOpen(group)) ended(group)
          } catch {
            ended(latest.current, 'This group order is no longer available.')
          }
        }
        return { ok: false, code, setup: SETUP_CODES.has(code), text: groupErrorMessage(error) }
      } finally {
        busy.current = false
        setPending(null)
      }
    },
    [token, ended],
  )

  const value = useMemo(() => {
    const group = state.group
    return {
      status: state.status,
      group,
      notice,
      pollNote,
      pending: pending?.name ?? null,
      pendingDish: pending?.dishId ?? null,
      target,
      setTarget,
      clearNotice: () => setNotice(null),
      retry: () => {
        setState({ status: 'loading', group: null })
        setAttempt((n) => n + 1)
      },
      start: () =>
        run('start', async () => {
          setNotice(null)
          show(await groupsApi.create(token))
          return { ok: true }
        }),
      join: (code) =>
        run('join', async () => {
          setNotice(null)
          show(await groupsApi.join(token, code))
          return { ok: true }
        }),
      setQuantity: (dishId, quantity) =>
        run('quantity', async () => {
          show(await groupsApi.setItem(token, latest.current.id, dishId, quantity))
          return { ok: true }
        }, { dishId }),
      blockedReason: (dishId) => groupBlockReason(group, refused, dishId),
      addDish: async (dishId) => {
        const outcome = await run('add', async () => {
          show(await groupsApi.setItem(token, latest.current.id, dishId, nextQuantity(latest.current, dishId)))
          return { ok: true, text: 'Added to the group order.' }
        }, { dishId })
        if (!outcome.ok) setRefused((previous) => rememberRefusal(previous, latest.current, dishId, outcome.code))
        return outcome
      },
      leave: () =>
        run('leave', async () => {
          await groupsApi.leave(token, latest.current.id)
          ended(null, 'You left the group order.')
          return { ok: true }
        }),
      close: () =>
        run('close', async () => {
          await groupsApi.close(token, latest.current.id)
          ended(null, 'You closed the group order.')
          return { ok: true }
        }),
      move: () =>
        run('move', async () => {
          const outcome = moveOutcome(await groupsApi.move(token, latest.current.id))
          if (outcome.moved) {
            await refreshCart()
            ended(null, outcome.text)
            setNotice({ text: outcome.text, skipped: outcome.skipped })
          } else {
            // The server keeps the group open: stay, and show why nothing moved.
            setNotice({ text: outcome.text, skipped: outcome.skipped })
            try {
              show(await groupsApi.get(token, latest.current.id))
            } catch {
              // The next poll shows the latest state.
            }
          }
          return { ok: true, moved: outcome.moved }
        }),
    }
  }, [state, notice, pollNote, pending, target, refused, run, show, ended, token, refreshCart])

  return <GroupContext.Provider value={value}>{children}</GroupContext.Provider>
}
