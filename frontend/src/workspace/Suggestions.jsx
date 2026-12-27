import { useEffect, useId, useState } from 'react'
import { Link } from 'react-router-dom'
import { suggestionsApi } from '../api/endpoints.js'
import { useAuth } from '../auth/context.js'
import Button from '../components/ui/Button.jsx'
import { rupees } from '../format.js'
import { AddTargetToggle } from '../groups/GroupSection.jsx'
import { blockedText } from '../groups/logic.js'
import useAddDish from '../groups/useAddDish.js'
import { VEG_LABELS, canAdd, safetyNote } from '../search/logic.js'
import { weatherLine } from './picks.js'

const VEG_MARK = { veg: 'border-success text-success', egg: 'border-warning text-warning', nonveg: 'border-danger text-danger' }

/** The square veg / egg / non-veg mark with its word; the word is what is read out. */
export function VegMark({ type }) {
  const label = VEG_LABELS[type]
  if (!label) return null
  return (
    <span className="inline-flex items-center gap-1 text-xs font-medium text-muted">
      <span className={`flex size-3 items-center justify-center border ${VEG_MARK[type]}`} aria-hidden="true">
        <span className="size-1.5 rounded-full bg-current" />
      </span>
      {label}
    </span>
  )
}

function PickCard({ dish, locked }) {
  // The same add flow and messages as search: my cart, or the group order.
  const adder = useAddDish()
  const [feedback, setFeedback] = useState(null)
  const note = safetyNote(dish.safety)
  const busy = adder.isAdding(dish.id)
  const blocked = adder.blocked(dish.id)
  const reasonId = useId()

  async function onAdd() {
    setFeedback(null)
    const outcome = await adder.add(dish.id)
    if (!outcome.skipped) setFeedback(outcome)
  }

  return (
    <li className="flex min-w-0 flex-col rounded-card border border-line bg-surface p-3">
      <p className="break-words text-sm font-semibold leading-snug">{dish.name}</p>
      <p className="mt-0.5 break-words text-xs text-muted">{dish.restaurant.name}</p>
      <div className="mt-1.5 flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
        <span className="text-sm font-semibold">{rupees(dish.price)}</span>
        <VegMark type={dish.veg_type} />
      </div>
      {note ? <p className={`mt-1 text-xs font-medium ${note.tone === 'danger' ? 'text-danger' : 'text-warning'}`}>{note.text}</p> : null}
      <div className="mt-auto pt-2">
        <Button
          size="sm"
          fullWidth
          onClick={onAdd}
          disabled={!canAdd(dish, dish.restaurant) || locked || adder.busy || Boolean(blocked)}
          loading={busy}
          aria-label={`Add ${dish.name} from ${dish.restaurant.name} to ${adder.where === 'group' ? 'the group order' : 'cart'}`}
          aria-describedby={blocked ? reasonId : undefined}
        >
          Add
        </Button>
        <p id={reasonId} aria-live="polite" className="mt-1 text-xs">
          {blocked ? (
            <span className="font-medium text-danger">{blockedText(blocked)}</span>
          ) : feedback ? (
            <span className={feedback.ok ? 'text-success' : 'text-danger'}>
              {feedback.text}{' '}
              {feedback.setup ? (
                <Link to="/onboarding" className="font-semibold underline underline-offset-4">
                  Finish your profile
                </Link>
              ) : null}
            </span>
          ) : null}
        </p>
      </div>
    </li>
  )
}

/**
 * GET /api/suggestions as a "Picks for …" section. An empty list or any error
 * (including a missing profile or address) hides it without a message: it is
 * normally empty at breakfast and late at night.
 */
export default function Suggestions({ locked = false }) {
  const { token } = useAuth()
  const [state, setState] = useState({ status: 'loading', data: null })

  useEffect(() => {
    const controller = new AbortController()
    suggestionsApi.get(token, { signal: controller.signal }).then(
      (data) => setState({ status: 'ready', data }),
      () => {
        if (!controller.signal.aborted) setState({ status: 'hidden', data: null })
      },
    )
    return () => controller.abort()
  }, [token])

  if (state.status === 'loading') {
    // Holds the space of one row of cards while loading.
    return <div className="mt-8 h-44 w-full animate-pulse rounded-card bg-brand-pale/50" aria-hidden="true" />
  }
  const dishes = state.data?.dishes ?? []
  if (state.status !== 'ready' || dishes.length === 0) return null

  return (
    <section className="mt-8 w-full text-left" aria-labelledby="picks-heading">
      <h2 id="picks-heading" className="text-lg font-bold">
        {state.data.label}
      </h2>
      {weatherLine(state.data.weather) ? <p className="mt-0.5 text-sm text-muted">{weatherLine(state.data.weather)}</p> : null}
      <AddTargetToggle className="mt-2" />
      <ul className="mt-3 grid grid-cols-2 gap-3 lg:grid-cols-4">
        {dishes.slice(0, 8).map((dish) => (
          <PickCard key={dish.id} dish={dish} locked={locked} />
        ))}
      </ul>
    </section>
  )
}
