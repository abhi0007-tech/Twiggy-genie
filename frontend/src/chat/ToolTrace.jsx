import Spinner from '../components/ui/Spinner.jsx'
import { toolLabel } from './events.js'

const STATUS = {
  pending: { text: 'Working', className: 'text-muted' },
  success: { text: 'Done', className: 'text-success' },
  error: { text: 'Failed', className: 'text-danger' },
  interrupted: { text: 'Not finished', className: 'text-warning' },
}

function StatusMark({ status }) {
  if (status === 'pending') return <Spinner className="size-3.5 text-brand-strong" />
  const path = status === 'success' ? 'm4 8.5 2.5 2.5L12 5.5' : 'M5 5l6 6M11 5l-6 6'
  return (
    <svg viewBox="0 0 16 16" className={`size-3.5 ${STATUS[status].className}`} aria-hidden="true">
      <path d={path} fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

/**
 * One row per real tool call: a human label, the tool name, its status and,
 * when opened, the server's short result summary. Never the tool arguments.
 */
export default function ToolTrace({ steps }) {
  if (!steps.length) return null
  return (
    <ul className="mb-3 space-y-1.5" aria-label="What Genie did">
      {steps.map((step) => {
        const status = STATUS[step.status] ?? STATUS.pending
        return (
          <li key={step.id}>
            <details className="group rounded-field border border-line bg-surface text-sm">
              <summary className="flex min-h-9 cursor-pointer pointer-coarse:min-h-11 list-none items-center gap-2 px-3 py-1.5 [&::-webkit-details-marker]:hidden">
                <StatusMark status={step.status} />
                <span className="font-medium">{toolLabel(step.name)}</span>
                <code className="truncate text-xs text-muted">{step.name}</code>
                <span className={`ml-auto shrink-0 text-xs font-semibold ${status.className}`}>{status.text}</span>
                <svg viewBox="0 0 16 16" className="size-3.5 shrink-0 text-muted transition-transform group-open:rotate-180" aria-hidden="true">
                  <path d="m4 6 4 4 4-4" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
              </summary>
              <p className="border-t border-line px-3 py-2 text-muted">
                {step.summary ? <>Result: {step.summary}</> : step.status === 'pending' ? 'Waiting for the result…' : 'No result summary.'}
              </p>
            </details>
          </li>
        )
      })}
    </ul>
  )
}
