import { useId } from 'react'
import { CITIES } from '../api/contract.js'
import TextField from '../components/ui/TextField.jsx'

/** City, label and street line, matching AddressWrite. No map or geocoding. */
export default function AddressFields({ value, onChange, errors = {}, disabled = false }) {
  const cityId = useId()
  const set = (patch) => onChange({ ...value, ...patch })
  return (
    <div className="space-y-4">
      <div>
        <label htmlFor={cityId} className="mb-1.5 block text-sm font-semibold">
          City
        </label>
        <select
          id={cityId}
          value={value.city}
          disabled={disabled}
          onChange={(event) => set({ city: event.target.value })}
          aria-invalid={errors.city ? true : undefined}
          aria-describedby={`${cityId}-hint${errors.city ? ` ${cityId}-error` : ''}`}
          className={`min-h-11 w-full rounded-field border bg-white px-3 text-[15px] focus:border-brand-strong focus:outline-none ${errors.city ? 'border-danger' : 'border-line'}`}
        >
          <option value="">Choose a city</option>
          {CITIES.map((city) => (
            <option key={city} value={city}>
              {city}
            </option>
          ))}
        </select>
        <p id={`${cityId}-hint`} className="mt-1.5 text-sm text-muted">
          Genie shows restaurants in this city. Delivery times are estimated from the city's centre point.
        </p>
        {errors.city ? (
          <p id={`${cityId}-error`} className="mt-1 text-sm font-medium text-danger">
            {errors.city}
          </p>
        ) : null}
      </div>
      <TextField
        label="Label"
        value={value.label}
        disabled={disabled}
        maxLength={100}
        onChange={(event) => set({ label: event.target.value })}
        placeholder="For example Home or Work"
        error={errors.label}
      />
      <TextField
        label="Street address"
        value={value.address_line}
        disabled={disabled}
        autoComplete="street-address"
        onChange={(event) => set({ address_line: event.target.value })}
        placeholder="House, street and area (optional)"
        error={errors.address_line}
      />
    </div>
  )
}
