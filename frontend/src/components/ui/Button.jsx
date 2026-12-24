import Spinner from './Spinner.jsx'

const VARIANTS = {
  primary: 'bg-brand-strong text-white hover:bg-brand-deep disabled:bg-brand-strong/50',
  secondary: 'border border-line bg-surface text-ink hover:border-brand-strong hover:text-brand-deep disabled:text-muted',
  ghost: 'text-brand-strong hover:bg-brand-pale hover:text-brand-deep disabled:text-muted',
  danger: 'bg-danger text-white hover:bg-danger/90 disabled:bg-danger/50',
}

const SIZES = {
  sm: 'min-h-9 px-3 text-sm pointer-coarse:min-h-11',
  md: 'min-h-11 px-4 text-[15px]',
  lg: 'min-h-12 px-6 text-base',
}

/**
 * A real <button>. While `loading` it is disabled and announces busy, which also
 * blocks duplicate submits of the same action.
 */
export default function Button({
  variant = 'primary',
  size = 'md',
  type = 'button',
  loading = false,
  disabled = false,
  fullWidth = false,
  className = '',
  children,
  ...props
}) {
  return (
    <button
      type={type}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      className={`inline-flex items-center justify-center gap-2 rounded-field font-semibold transition-colors disabled:cursor-not-allowed ${VARIANTS[variant]} ${SIZES[size]} ${fullWidth ? 'w-full' : ''} ${className}`}
      {...props}
    >
      {loading ? <Spinner className="size-4" /> : null}
      {children}
    </button>
  )
}
