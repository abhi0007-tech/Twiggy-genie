import { useId } from 'react'

/**
 * Labelled input with hint and error text wired to aria-describedby. `end` renders
 * inside the field on the right (for example a show/hide password button).
 */
export default function TextField({ label, hint, error, end, id, className = '', inputClassName = '', ...props }) {
  const generated = useId()
  const inputId = id ?? generated
  const hintId = hint ? `${inputId}-hint` : undefined
  const errorId = error ? `${inputId}-error` : undefined
  const describedBy = [hintId, errorId].filter(Boolean).join(' ') || undefined

  return (
    <div className={className}>
      <label htmlFor={inputId} className="mb-1.5 block text-sm font-semibold text-ink">
        {label}
      </label>
      <div className="relative">
        <input
          id={inputId}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy}
          className={`block min-h-11 w-full rounded-field border bg-white px-3.5 text-[15px] text-ink placeholder:text-muted/80 focus:border-brand-strong focus:outline-none focus-visible:outline-2 focus-visible:outline-offset-0 ${error ? 'border-danger' : 'border-line'} ${end ? 'pr-12' : ''} ${inputClassName}`}
          {...props}
        />
        {end ? <div className="absolute inset-y-0 right-1 flex items-center">{end}</div> : null}
      </div>
      {hint ? (
        <p id={hintId} className="mt-1.5 text-sm text-muted">
          {hint}
        </p>
      ) : null}
      {error ? (
        <p id={errorId} className="mt-1.5 text-sm font-medium text-danger">
          {error}
        </p>
      ) : null}
    </div>
  )
}
