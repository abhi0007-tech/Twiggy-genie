import { useCallback, useEffect, useId, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { catalogueApi } from '../api/endpoints.js'
import { useAuth } from '../auth/context.js'
import { BrandIcon } from '../components/brand/Brand.jsx'
import Alert from '../components/ui/Alert.jsx'
import Button from '../components/ui/Button.jsx'
import Spinner from '../components/ui/Spinner.jsx'
import { AddTargetToggle } from '../groups/GroupSection.jsx'
import { blockedText } from '../groups/logic.js'
import useAddDish from '../groups/useAddDish.js'
import { minutes, rupees } from '../format.js'
import { SEARCH_LIMIT, VEG_LABELS, canAdd, groupByRestaurant, loadErrorMessage, safetyNote, searchFilters, SETUP_CODES } from './logic.js'

// Names come from the dataset and are rendered as React text only (escaped).
// Neither dishes nor restaurants carry descriptions in these responses.

const EMPTY_FORM = { text: '', vegOnly: false, maxPrice: '', minRating: '' }

function Stars({ rating }) {
  return (
    <span className="inline-flex items-center gap-1">
      <svg viewBox="0 0 16 16" className="size-3.5 text-brand" aria-hidden="true">
        <path d="M8 1.5l1.9 4 4.4.5-3.3 3 .9 4.3L8 11.1 4.1 13.3l.9-4.3-3.3-3 4.4-.5z" fill="currentColor" />
      </svg>
      <span>
        <span className="sr-only">Rated </span>
        {rating}
      </span>
    </span>
  )
}

function OpenBadge({ open }) {
  return (
    <span className={`rounded-full px-2 py-0.5 text-xs font-semibold ${open ? 'bg-success-pale text-success' : 'bg-danger-pale text-danger'}`}>
      {open ? 'Open' : 'Closed'}
    </span>
  )
}

function SetupLink() {
  return (
    <Link to="/onboarding" className="font-semibold underline underline-offset-4">
      Finish your profile
    </Link>
  )
}

function DishRow({ dish, restaurant, locked }) {
  // My cart, or the group order while "Adding to: Group" is on.
  const adder = useAddDish()
  const [feedback, setFeedback] = useState(null)
  const note = safetyNote(dish.safety)
  const addable = canAdd(dish, restaurant)
  const busy = adder.isAdding(dish.id)
  const blocked = adder.blocked(dish.id)
  const reasonId = useId()

  async function onAdd() {
    setFeedback(null)
    const outcome = await adder.add(dish.id)
    if (!outcome.skipped) setFeedback(outcome)
  }

  return (
    <li className="flex gap-3 py-4">
      <div className="flex size-14 shrink-0 items-center justify-center rounded-field border border-line bg-white" aria-hidden="true">
        <BrandIcon className="size-8 opacity-60" />
      </div>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
          <p className="min-w-0 break-words font-semibold">{dish.name}</p>
          <p className="shrink-0 font-semibold">{rupees(dish.price)}</p>
        </div>
        <p className="mt-0.5 text-sm text-muted">
          {[
            VEG_LABELS[dish.veg_type],
            dish.jain_friendly ? 'Jain-friendly' : null,
            `Spice ${dish.spice_level}/5`,
            `About ${minutes(dish.delivery_minutes)}`,
          ]
            .filter(Boolean)
            .join(' · ')}
        </p>
        <p className="text-sm text-muted">{dish.allergens.length ? `Lists: ${dish.allergens.join(', ')}` : 'No allergens listed'}</p>
        {note ? <p className={`mt-1 text-sm font-medium ${note.tone === 'danger' ? 'text-danger' : 'text-warning'}`}>{note.text}</p> : null}
        <div className="mt-2 flex flex-wrap items-center gap-3">
          <Button
            size="sm"
            onClick={onAdd}
            disabled={!addable || locked || adder.busy || Boolean(blocked)}
            loading={busy}
            aria-label={`Add ${dish.name} to ${adder.where === 'group' ? 'the group order' : 'cart'}`}
            aria-describedby={blocked ? reasonId : undefined}
          >
            Add
          </Button>
          <p id={reasonId} aria-live="polite" className="text-sm">
            {blocked ? (
              <span className="font-medium text-danger">{blockedText(blocked)}</span>
            ) : feedback ? (
              <span className={feedback.ok ? 'text-success' : 'text-danger'}>
                {feedback.text} {feedback.setup ? <SetupLink /> : null}
              </span>
            ) : null}
          </p>
        </div>
      </div>
    </li>
  )
}

function Menu({ restaurantId, onBack, locked }) {
  const { token } = useAuth()
  const [state, setState] = useState({ status: 'loading' })
  const [attempt, setAttempt] = useState(0)
  const heading = useRef(null)

  useEffect(() => {
    let current = true
    catalogueApi.menu(token, restaurantId).then(
      (menu) => current && setState({ status: 'ready', menu }),
      (error) => current && setState({ status: 'error', error }),
    )
    return () => {
      current = false
    }
  }, [token, restaurantId, attempt])

  useEffect(() => {
    if (state.status === 'ready') heading.current?.focus()
  }, [state.status])

  return (
    <section aria-label="Menu">
      <button type="button" onClick={onBack} className="text-sm font-semibold text-brand-strong underline-offset-4 hover:underline">
        ← Back to results
      </button>
      {state.status === 'loading' ? (
        <div className="flex justify-center py-16 text-brand-strong">
          <Spinner label="Loading the menu" className="size-7" />
        </div>
      ) : null}
      {state.status === 'error' ? (
        <Alert
          tone="error"
          className="mt-4"
          title="Couldn't load this menu"
          action={
            <Button size="sm" variant="secondary" onClick={() => { setState({ status: 'loading' }); setAttempt((n) => n + 1) }}>
              Retry
            </Button>
          }
        >
          {loadErrorMessage(state.error)} {SETUP_CODES.has(state.error?.code) ? <SetupLink /> : null}
        </Alert>
      ) : null}
      {state.status === 'ready' ? (
        <>
          <div className="mt-4 border-b border-line pb-4">
            <h2 ref={heading} tabIndex={-1} className="text-2xl font-bold focus:outline-none">
              {state.menu.restaurant.name}
            </h2>
            <p className="mt-1 flex flex-wrap items-center gap-2 text-sm text-muted">
              <span>{state.menu.restaurant.cuisine}</span>
              <span aria-hidden="true">·</span>
              <Stars rating={state.menu.restaurant.rating} />
              <OpenBadge open={state.menu.restaurant.is_open} />
            </p>
            {!state.menu.restaurant.is_open ? (
              <p className="mt-2 text-sm text-danger">This restaurant is closed right now, so its dishes can’t be added.</p>
            ) : null}
            <AddTargetToggle className="mt-3" />
          </div>
          {state.menu.items.length ? (
            <ul className="divide-y divide-line" aria-label={`Dishes at ${state.menu.restaurant.name}`}>
              {state.menu.items.map((dish) => (
                <DishRow key={dish.id} dish={dish} restaurant={state.menu.restaurant} locked={locked} />
              ))}
            </ul>
          ) : (
            <p className="py-10 text-center text-muted">This restaurant has no dishes listed.</p>
          )}
        </>
      ) : null}
    </section>
  )
}

/**
 * Direct search: GET /api/restaurants/search returns dishes from open
 * restaurants in the delivery city (dishes your profile blocks are left out),
 * grouped here by restaurant. Opening one loads its full menu.
 */
export default function SearchView({ request, onBack, locked }) {
  const { token } = useAuth()
  const [form, setForm] = useState({ ...EMPTY_FORM, text: request?.text ?? '' })
  const [errors, setErrors] = useState({})
  const [results, setResults] = useState({ status: 'idle' })
  const [openRestaurant, setOpenRestaurant] = useState(null)
  const abort = useRef(null)
  const ids = { text: useId(), price: useId(), rating: useId(), veg: useId() }

  const run = useCallback(
    async (values) => {
      const { filters, errors: found } = searchFilters(values)
      setErrors(found ?? {})
      if (!filters) return
      abort.current?.abort()
      const controller = new AbortController()
      abort.current = controller
      setOpenRestaurant(null)
      setResults({ status: 'loading' })
      try {
        const response = await catalogueApi.search(token, filters, { signal: controller.signal })
        setResults({ status: 'ready', city: response.city, count: response.items.length, groups: groupByRestaurant(response.items) })
      } catch (error) {
        if (error?.name !== 'AbortError') setResults({ status: 'error', error })
      }
    },
    [token],
  )

  // A search typed in the header arrives here as a new request.
  useEffect(() => {
    if (!request) return
    const values = { ...EMPTY_FORM, text: request.text }
    setForm(values)
    run(values)
  }, [request, run])

  useEffect(() => () => abort.current?.abort(), [])

  return (
    <div className="mx-auto w-full max-w-4xl px-4 py-5 sm:px-6">
      <div className="flex items-center justify-between gap-3">
        <button type="button" onClick={onBack} className="inline-flex min-h-11 items-center gap-1 font-semibold text-brand-strong underline-offset-4 hover:underline">
          ← Back to Genie
        </button>
      </div>

      <form
        role="search"
        aria-label="Search dishes or restaurants"
        onSubmit={(event) => {
          event.preventDefault()
          run(form)
        }}
        className="mt-3 rounded-card border border-line bg-surface p-4"
        noValidate
      >
        <div className="flex gap-2">
          <label htmlFor={ids.text} className="sr-only">
            Dish or restaurant
          </label>
          <input
            id={ids.text}
            type="search"
            value={form.text}
            maxLength={200}
            onChange={(event) => setForm({ ...form, text: event.target.value })}
            placeholder="Search dishes or restaurants"
            aria-invalid={errors.text ? true : undefined}
            className="min-h-11 w-full rounded-field border border-line bg-white px-3.5 text-base placeholder:text-muted focus:border-brand-strong focus:outline-none"
          />
          <Button type="submit" loading={results.status === 'loading'}>
            Search
          </Button>
        </div>
        <div className="mt-3 flex flex-wrap items-end gap-4 text-sm">
          <label htmlFor={ids.veg} className="inline-flex min-h-11 cursor-pointer items-center gap-2">
            <input
              id={ids.veg}
              type="checkbox"
              checked={form.vegOnly}
              onChange={(event) => setForm({ ...form, vegOnly: event.target.checked })}
              className="size-4 accent-brand-strong"
            />
            Veg only
          </label>
          <div>
            <label htmlFor={ids.price} className="mb-1 block font-semibold">
              Max price (₹)
            </label>
            <input
              id={ids.price}
              inputMode="decimal"
              value={form.maxPrice}
              onChange={(event) => setForm({ ...form, maxPrice: event.target.value })}
              placeholder="Any"
              aria-invalid={errors.maxPrice ? true : undefined}
              className={`min-h-11 w-28 rounded-field border bg-white px-3 text-base focus:border-brand-strong focus:outline-none ${errors.maxPrice ? 'border-danger' : 'border-line'}`}
            />
          </div>
          <div>
            <label htmlFor={ids.rating} className="mb-1 block font-semibold">
              Min rating
            </label>
            <select
              id={ids.rating}
              value={form.minRating}
              onChange={(event) => setForm({ ...form, minRating: event.target.value })}
              className="min-h-11 rounded-field border border-line bg-white px-3 text-base focus:border-brand-strong focus:outline-none"
            >
              <option value="">Any</option>
              {['3', '3.5', '4', '4.5'].map((value) => (
                <option key={value} value={value}>
                  {value}+
                </option>
              ))}
            </select>
          </div>
        </div>
        {errors.text || errors.maxPrice ? (
          <p className="mt-2 text-sm font-medium text-danger" role="alert">
            {errors.text ?? errors.maxPrice}
          </p>
        ) : null}
      </form>

      <div className="mt-5">
        {openRestaurant ? (
          <Menu restaurantId={openRestaurant} onBack={() => setOpenRestaurant(null)} locked={locked} />
        ) : (
          <Results results={results} onOpen={setOpenRestaurant} onRetry={() => run(form)} />
        )}
      </div>
    </div>
  )
}

function Results({ results, onOpen, onRetry }) {
  if (results.status === 'idle') {
    return <p className="py-10 text-center text-muted">Search for a dish or restaurant in your delivery city.</p>
  }
  if (results.status === 'loading') {
    return (
      <div className="flex justify-center py-16 text-brand-strong">
        <Spinner label="Searching" className="size-7" />
      </div>
    )
  }
  if (results.status === 'error') {
    return (
      <Alert
        tone="error"
        title="Search failed"
        action={
          <Button size="sm" variant="secondary" onClick={onRetry}>
            Retry
          </Button>
        }
      >
        {loadErrorMessage(results.error)} {SETUP_CODES.has(results.error?.code) ? <SetupLink /> : null}
      </Alert>
    )
  }
  if (!results.groups.length) {
    return (
      <p className="py-10 text-center text-muted" role="status">
        Nothing matched in {results.city}. Try another word or fewer filters.
      </p>
    )
  }
  return (
    <section aria-label="Search results">
      <p className="text-sm text-muted" role="status">
        {results.count} {results.count === 1 ? 'dish' : 'dishes'} from {results.groups.length}{' '}
        {results.groups.length === 1 ? 'restaurant' : 'restaurants'} in {results.city}
        {results.count >= SEARCH_LIMIT ? `. Showing the first ${SEARCH_LIMIT} matches; add a word or a filter to narrow it.` : '.'}
      </p>
      <ul className="mt-3 grid gap-3 sm:grid-cols-2">
        {results.groups.map(({ restaurant, dishes }) => (
          <li key={restaurant.id}>
            <button
              type="button"
              onClick={() => onOpen(restaurant.id)}
              className="flex h-full w-full flex-col rounded-card border border-line bg-surface p-4 text-left transition-colors hover:border-brand-strong"
            >
              <span className="flex w-full items-start justify-between gap-3">
                <span className="min-w-0 break-words text-lg font-bold">{restaurant.name}</span>
                <OpenBadge open={restaurant.is_open} />
              </span>
              <span className="mt-1 flex flex-wrap items-center gap-2 text-sm text-muted">
                <span>{restaurant.cuisine}</span>
                <span aria-hidden="true">·</span>
                <Stars rating={restaurant.rating} />
              </span>
              <span className="mt-2 text-sm">
                {dishes.length} matching {dishes.length === 1 ? 'dish' : 'dishes'}:{' '}
                <span className="text-muted">{dishes.slice(0, 3).map((dish) => dish.name).join(', ')}{dishes.length > 3 ? ', …' : ''}</span>
              </span>
              <span className="mt-3 text-sm font-semibold text-brand-strong">View menu →</span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  )
}
