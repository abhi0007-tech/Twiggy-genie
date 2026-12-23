const TONES = {
  error: 'border-danger/30 bg-danger-pale text-danger',
  warning: 'border-warning/30 bg-warning-pale text-warning',
  success: 'border-success/30 bg-success-pale text-success',
  info: 'border-line bg-surface text-ink',
}

/**
 * An inline message. Errors are announced immediately (role="alert"); other
 * tones politely (role="status"). Pass `action` for a retry button.
 */
export default function Alert({ tone = 'info', title, children, action, className = '' }) {
  return (
    <div role={tone === 'error' ? 'alert' : 'status'} className={`rounded-field border px-4 py-3 text-sm ${TONES[tone]} ${className}`}>
      <div className="flex items-start justify-between gap-3">
        <div>
          {title ? <p className="font-semibold">{title}</p> : null}
          {children ? <div className={title ? 'mt-0.5' : ''}>{children}</div> : null}
        </div>
        {action}
      </div>
    </div>
  )
}
