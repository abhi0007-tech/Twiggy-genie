import { useId, useState } from 'react'
import { ALLERGENS, DIETS } from '../api/contract.js'
import Button from '../components/ui/Button.jsx'
import { cleanAllergen } from './forms.js'

const stroke = { fill: 'none', stroke: 'currentColor', strokeWidth: 1.6, strokeLinecap: 'round', strokeLinejoin: 'round' }

const DIET_ICONS = {
  veg: (
    <path {...stroke} d="M5 19c0-8 5-13 14-14-1 9-6 14-14 14Zm0 0 8-8" />
  ),
  nonveg: (
    <path {...stroke} d="M14.5 4.5a5 5 0 0 1 3.5 8.5l-4 1-3.5 3.5a1.8 1.8 0 1 1-2.5 2.5 1.8 1.8 0 1 1-2.5-2.5 1.8 1.8 0 1 1 2.5-2.5L11.5 11.5l1-4a5 5 0 0 1 2-3Z" />
  ),
  eggetarian: <path {...stroke} d="M12 3c3.5 0 6.5 6 6.5 10.5a6.5 6.5 0 0 1-13 0C5.5 9 8.5 3 12 3Z" />,
  jain: (
    <path
      {...stroke}
      d="M12 18c-2.5-2-3.5-4.5-3.5-7S10 6 12 4.5C14 6 15.5 8.5 15.5 11S14.5 16 12 18Zm0 0c-3 0-6.5-1.5-8-5 2.5-.5 4.5 0 6 1m2 4c3 0 6.5-1.5 8-5-2.5-.5-4.5 0-6 1"
    />
  ),
}

function CheckBadge() {
  return (
    <span className="absolute right-2 top-2 hidden size-5 items-center justify-center rounded-full bg-brand-strong text-white peer-checked:flex">
      <svg viewBox="0 0 16 16" className="size-3" aria-hidden="true">
        <path d="m3.5 8.5 3 3 6-7" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    </span>
  )
}

/**
 * Diet (required), allergies (known chips plus custom entries) and the soft
 * preferred budget. Controlled: `value` comes from preferencesFromProfile().
 */
export default function PreferencesFields({ value, onChange, errors = {}, disabled = false }) {
  const [customText, setCustomText] = useState('')
  const ids = { diet: useId(), allergens: useId(), budget: useId(), custom: useId() }
  const set = (patch) => onChange({ ...value, ...patch })

  const toggleKnown = (allergen) =>
    set({ known: value.known.includes(allergen) ? value.known.filter((item) => item !== allergen) : [...value.known, allergen] })

  const addCustom = () => {
    const allergen = cleanAllergen(customText)
    if (!allergen) return
    const exists = [...value.known, ...value.custom].some((item) => item.toLowerCase() === allergen.toLowerCase())
    if (!exists) set({ custom: [...value.custom, allergen] })
    setCustomText('')
  }

  const hasAllergies = value.known.length + value.custom.length > 0

  return (
    <div className="space-y-8">
      <fieldset disabled={disabled} aria-describedby={errors.diet ? `${ids.diet}-error` : undefined}>
        <legend className="text-xl font-bold sm:text-2xl">Food preferences</legend>
        <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
          {DIETS.map((diet) => (
            <label key={diet.value} className="relative block cursor-pointer">
              <input
                type="radio"
                name={ids.diet}
                value={diet.value}
                checked={value.diet === diet.value}
                onChange={() => set({ diet: diet.value })}
                className="peer sr-only"
              />
              <span className="flex min-h-28 flex-col items-center justify-center gap-2 rounded-card border border-line bg-white px-2 py-4 text-center transition-colors peer-checked:border-2 peer-checked:border-brand-strong peer-checked:bg-brand-pale peer-focus-visible:outline-3 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-brand-strong hover:border-brand-strong">
                <svg viewBox="0 0 24 24" className="size-8 text-ink" aria-hidden="true">
                  {DIET_ICONS[diet.value]}
                </svg>
                <span className="font-semibold">{diet.label}</span>
                <span className="text-xs text-muted">{diet.hint}</span>
              </span>
              <CheckBadge />
            </label>
          ))}
        </div>
        {errors.diet ? (
          <p id={`${ids.diet}-error`} className="mt-2 text-sm font-medium text-danger">
            {errors.diet}
          </p>
        ) : null}
      </fieldset>

      <fieldset disabled={disabled}>
        <div className="flex items-baseline justify-between gap-3">
          <legend className="text-xl font-bold sm:text-2xl">Allergies</legend>
          {hasAllergies ? (
            <button
              type="button"
              onClick={() => set({ known: [], custom: [] })}
              className="text-sm font-semibold text-brand-strong underline-offset-4 hover:underline"
            >
              Clear all
            </button>
          ) : null}
        </div>
        <p className="mt-1 text-sm text-muted">Dishes that list a known allergen you pick here can't be added to your cart.</p>
        <div className="mt-4 flex flex-wrap gap-2">
          {ALLERGENS.map((allergen) => (
            <label key={allergen.value} className="cursor-pointer">
              <input
                type="checkbox"
                checked={value.known.includes(allergen.value)}
                onChange={() => toggleKnown(allergen.value)}
                className="peer sr-only"
              />
              <span className="inline-flex min-h-11 items-center gap-1.5 rounded-full border border-line bg-white px-4 text-sm transition-colors peer-checked:border-brand-strong peer-checked:bg-brand-pale peer-checked:font-semibold peer-focus-visible:outline-3 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-brand-strong hover:border-brand-strong">
                {value.known.includes(allergen.value) ? (
                  <svg viewBox="0 0 16 16" className="size-3.5 text-brand-strong" aria-hidden="true">
                    <path d="m3.5 8.5 3 3 6-7" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
                  </svg>
                ) : null}
                {allergen.label}
              </span>
            </label>
          ))}
        </div>
        {value.custom.length ? (
          <ul className="mt-3 flex flex-wrap gap-2" aria-label="Other allergies">
            {value.custom.map((allergen) => (
              <li key={allergen} className="inline-flex min-h-11 items-center gap-1 rounded-full border border-brand-strong bg-brand-pale pl-4 pr-1 text-sm font-semibold">
                {allergen}
                <button
                  type="button"
                  onClick={() => set({ custom: value.custom.filter((item) => item !== allergen) })}
                  aria-label={`Remove ${allergen}`}
                  className="inline-flex size-9 items-center justify-center rounded-full text-muted hover:bg-white pointer-coarse:size-11 hover:text-ink"
                >
                  <svg viewBox="0 0 16 16" className="size-3.5" aria-hidden="true">
                    <path d="m4 4 8 8M12 4l-8 8" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
                  </svg>
                </button>
              </li>
            ))}
          </ul>
        ) : null}
        <div className="mt-3">
          <label htmlFor={ids.custom} className="sr-only">
            Add another allergy
          </label>
          <div className="flex gap-2">
            <input
              id={ids.custom}
              value={customText}
              onChange={(event) => setCustomText(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Enter') {
                  event.preventDefault()
                  addCustom()
                }
              }}
              placeholder="Add another allergy (optional)"
              className="min-h-11 w-full rounded-field border border-line bg-white px-3.5 text-base placeholder:text-muted focus:border-brand-strong focus:outline-none"
            />
            <Button variant="secondary" onClick={addCustom} disabled={!cleanAllergen(customText)}>
              Add
            </Button>
          </div>
          <p className="mt-1.5 text-sm text-muted">Menus only list some allergens. For one they don't list, dishes are marked unverified, never safe, and need your OK before ordering.</p>
        </div>
        {errors.allergens ? <p className="mt-2 text-sm font-medium text-danger">{errors.allergens}</p> : null}
      </fieldset>

      <div>
        <label htmlFor={ids.budget} className="block text-xl font-bold sm:text-2xl">
          Preferred budget <span className="text-base font-medium text-muted">(optional)</span>
        </label>
        <div className="relative mt-3">
          <span className="pointer-events-none absolute inset-y-0 left-3.5 flex items-center text-muted" aria-hidden="true">
            ₹
          </span>
          <input
            id={ids.budget}
            inputMode="decimal"
            autoComplete="off"
            disabled={disabled}
            value={value.budget}
            onChange={(event) => set({ budget: event.target.value })}
            placeholder="No preference"
            aria-invalid={errors.default_budget ? true : undefined}
            aria-describedby={`${ids.budget}-hint${errors.default_budget ? ` ${ids.budget}-error` : ''}`}
            className={`min-h-11 w-full rounded-field border bg-white pl-8 pr-3.5 text-base placeholder:text-muted focus:border-brand-strong focus:outline-none ${errors.default_budget ? 'border-danger' : 'border-line'}`}
          />
        </div>
        <p id={`${ids.budget}-hint`} className="mt-1.5 text-sm text-muted">
          A soft preference: Genie warns you before an order goes over it. A budget you state in a request is a hard limit.
        </p>
        {errors.default_budget ? (
          <p id={`${ids.budget}-error`} className="mt-1 text-sm font-medium text-danger">
            {errors.default_budget}
          </p>
        ) : null}
      </div>
    </div>
  )
}
