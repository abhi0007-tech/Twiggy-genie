// Form <-> API conversion for the profile and address contracts
// (backend/schemas/profile.py). The backend stays authoritative: these checks only
// catch obvious mistakes early, and server field errors are shown as well.
import { ALLERGENS, CITIES, DIETS } from '../api/contract.js'

const KNOWN = new Set(ALLERGENS.map((item) => item.value))

/** "300.00" -> "300", "249.50" -> "249.50" */
export function formatAmount(value) {
  if (value === null || value === undefined || value === '') return ''
  const text = String(value)
  return text.endsWith('.00') ? text.slice(0, -3) : text
}

/** @param {import('../api/contract.js').Profile|null} profile */
export function preferencesFromProfile(profile) {
  const allergens = profile?.allergens ?? []
  return {
    diet: profile?.diet ?? '',
    known: allergens.filter((item) => KNOWN.has(item)),
    custom: allergens.filter((item) => !KNOWN.has(item)),
    budget: formatAmount(profile?.default_budget),
  }
}

/** One custom allergen: trimmed, inner spaces collapsed. Empty means "nothing to add". */
export function cleanAllergen(text) {
  return text.split(/\s+/).filter(Boolean).join(' ')
}

/** @returns {{payload?: import('../api/contract.js').Profile, errors: Record<string, string>}} */
export function preferencesPayload(form) {
  const errors = {}
  if (!DIETS.some((diet) => diet.value === form.diet)) errors.diet = 'Choose how you eat.'
  const budget = form.budget.trim().replace(/,/g, '')
  if (budget && !/^\d{1,10}(\.\d{1,2})?$/.test(budget)) {
    errors.default_budget = 'Enter an amount in rupees, like 300 or 249.50.'
  }
  if (Object.keys(errors).length) return { errors }
  const seen = new Set()
  const allergens = [...form.known, ...form.custom].filter((item) => {
    const key = item.toLowerCase()
    if (seen.has(key)) return false
    seen.add(key)
    return true
  })
  return { errors, payload: { diet: form.diet, allergens, default_budget: budget || null } }
}

export const EMPTY_ADDRESS = { city: '', label: '', address_line: '' }

/** @param {import('../api/contract.js').Address} address */
export function addressForm(address) {
  return { city: address.city, label: address.label, address_line: address.address_line ?? '' }
}

/** True when nothing was typed or chosen, so onboarding can save preferences only. */
export function isBlankAddress(form) {
  return !form.city && !form.label.trim() && !form.address_line.trim()
}

/**
 * Coordinates are optional: without them the server uses the city's default
 * point. When editing an address in the same city, its stored coordinates are kept.
 *
 * @param {typeof EMPTY_ADDRESS} form
 * @param {import('../api/contract.js').Address} [existing]
 */
export function addressPayload(form, existing) {
  const errors = {}
  if (!CITIES.includes(form.city)) errors.city = 'Choose your city.'
  const label = form.label.trim()
  if (label.length > 100) errors.label = 'Use 100 characters or fewer.'
  if (Object.keys(errors).length) return { errors }
  const payload = { city: form.city, address_line: form.address_line.trim() || null }
  if (label) payload.label = label
  if (existing && existing.city === form.city) {
    payload.lat = existing.lat
    payload.lng = existing.lng
  }
  return { errors, payload }
}

/** Server field errors use API names (for example "allergens.0"); fold them onto form fields. */
export function fieldErrorsFrom(error) {
  const result = {}
  for (const [field, message] of Object.entries(error?.fieldErrors ?? {})) {
    const key = field.split('.')[0]
    if (!result[key]) result[key] = message
  }
  return result
}
