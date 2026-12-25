import { useId, useState } from 'react'
import { Link } from 'react-router-dom'
import Button from '../components/ui/Button.jsx'
import { rupees } from '../format.js'
import { clockTime } from '../orders/tracking.js'
import { useGroupOrder } from './context.js'
import { MAX_LINE_QUANTITY, blockedText, isHost, isOpen, memberName } from './logic.js'

function SetupLink() {
  return (
    <Link to="/onboarding" className="font-semibold underline underline-offset-4">
      Finish your profile
    </Link>
  )
}

/** A failed action's message, read out when it appears. */
function ActionError({ result }) {
  return (
    <p className="mt-2 text-sm text-danger" role="alert">
      {result.text} {result.setup ? <SetupLink /> : null}
    </p>
  )
}

/** "Adding to: Group | My cart", shown only while in an open group. Decides what Add buttons do. */
export function AddTargetToggle({ className = '' }) {
  const group = useGroupOrder()
  const name = useId()
  if (!isOpen(group.group)) return null
  const options = [
    { value: 'group', label: 'Group' },
    { value: 'cart', label: 'My cart' },
  ]
  return (
    <fieldset className={`flex flex-wrap items-center gap-2 text-sm ${className}`}>
      <legend className="sr-only">Add buttons add to</legend>
      <span aria-hidden="true" className="font-semibold">
        Adding to:
      </span>
      {options.map((option) => (
        <label key={option.value} className="cursor-pointer">
          <input
            type="radio"
            name={name}
            value={option.value}
            checked={group.target === option.value}
            onChange={() => group.setTarget(option.value)}
            className="peer sr-only"
          />
          <span className="inline-flex min-h-9 items-center rounded-full border border-line bg-white px-3 font-medium peer-checked:border-brand-strong peer-checked:bg-brand-strong peer-checked:text-white peer-focus-visible:outline-3 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-brand-strong pointer-coarse:min-h-11">
            {option.label}
          </span>
        </label>
      ))}
    </fieldset>
  )
}

function Notice({ notice, onDismiss }) {
  return (
    <div className="mt-3 rounded-field border border-line bg-white p-3 text-sm" role="status">
      <p>{notice.text}</p>
      {notice.skipped?.length ? (
        <ul className="mt-1 space-y-0.5 text-danger">
          {notice.skipped.map((line, index) => (
            <li key={`${line.name}-${index}`}>
              {line.name}: {line.text}
            </li>
          ))}
        </ul>
      ) : null}
      <Button size="sm" variant="ghost" className="mt-1 -ml-3" onClick={onDismiss}>
        Dismiss
      </Button>
    </div>
  )
}

function NotInGroup() {
  const group = useGroupOrder()
  const [code, setCode] = useState('')
  const [result, setResult] = useState(null)
  const inputId = useId()
  const busy = group.pending !== null

  async function start() {
    setResult(null)
    const outcome = await group.start()
    if (!outcome.ok && !outcome.skipped) setResult(outcome)
  }

  async function join(event) {
    event.preventDefault()
    setResult(null)
    const outcome = await group.join(code)
    if (outcome.ok) setCode('')
    else if (!outcome.skipped) setResult(outcome)
  }

  return (
    <>
      <p className="mt-1 text-sm text-muted">Order together: everyone adds dishes, then the host checks out.</p>
      <Button size="sm" className="mt-3" onClick={start} loading={group.pending === 'start'} disabled={busy}>
        Start group order
      </Button>
      <form className="mt-3" onSubmit={join}>
        <label htmlFor={inputId} className="block text-sm font-semibold">
          Join with code
        </label>
        <div className="mt-1 flex gap-2">
          <input
            id={inputId}
            value={code}
            onChange={(event) => setCode(event.target.value.toUpperCase())}
            maxLength={8}
            autoComplete="off"
            autoCapitalize="characters"
            spellCheck={false}
            placeholder="ABC234"
            className="min-h-11 w-32 rounded-field border border-line bg-white px-3 text-base uppercase tracking-widest focus:border-brand-strong focus:outline-none"
          />
          <Button size="sm" type="submit" className="min-h-11" loading={group.pending === 'join'} disabled={busy || !code.trim()}>
            Join
          </Button>
        </div>
      </form>
      {result ? <ActionError result={result} /> : null}
    </>
  )
}

function CopyCode({ code }) {
  const [copied, setCopied] = useState(null)
  async function copy() {
    try {
      await navigator.clipboard.writeText(code)
      setCopied('Copied.')
    } catch {
      setCopied(`Couldn’t copy. The code is ${code}.`)
    }
  }
  return (
    <div className="flex flex-wrap items-center gap-2">
      <p className="text-sm">
        Code: <span className="font-mono text-base font-bold tracking-widest">{code}</span>
      </p>
      <Button size="sm" variant="secondary" onClick={copy} aria-label={`Copy group code ${code}`}>
        Copy
      </Button>
      <span className="text-xs text-muted" aria-live="polite">
        {copied}
      </span>
    </div>
  )
}

function OwnLine({ line, busy, onSet }) {
  return (
    <div className="flex items-center gap-1">
      <button
        type="button"
        onClick={() => onSet(line.quantity - 1)}
        disabled={busy}
        aria-label={line.quantity === 1 ? `Remove ${line.name}` : `One less ${line.name}`}
        className="inline-flex size-8 items-center justify-center rounded-field border border-line bg-white font-semibold text-brand-strong hover:text-brand-deep disabled:text-muted/50 pointer-coarse:size-11"
      >
        −
      </button>
      <span className="w-6 text-center text-sm font-semibold" aria-label={`${line.quantity} of ${line.name}`}>
        {line.quantity}
      </span>
      <button
        type="button"
        onClick={() => onSet(line.quantity + 1)}
        disabled={busy || line.quantity >= MAX_LINE_QUANTITY}
        aria-label={`One more ${line.name}`}
        className="inline-flex size-8 items-center justify-center rounded-field border border-line bg-white font-semibold text-brand-strong hover:text-brand-deep disabled:text-muted/50 pointer-coarse:size-11"
      >
        +
      </button>
      <Button size="sm" variant="ghost" onClick={() => onSet(0)} disabled={busy} aria-label={`Remove ${line.name}`}>
        Remove
      </Button>
    </div>
  )
}

function Member({ member, busy, onSet }) {
  return (
    <li className="py-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="font-semibold">
          {memberName(member)}{' '}
          {member.is_host ? <span className="ml-1 rounded-full bg-brand-pale px-2 py-0.5 text-xs font-semibold text-ink">Host</span> : null}
        </p>
        <p className="text-sm font-semibold">{rupees(member.subtotal)}</p>
      </div>
      {member.lines.length ? (
        <ul className="mt-1 space-y-2">
          {member.lines.map((line) => (
            <li key={line.dish_id} className="text-sm">
              <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
                <span className={`min-w-0 break-words ${line.blocked ? 'text-muted line-through' : ''}`}>
                  {member.is_you ? line.name : `${line.quantity} × ${line.name}`}
                </span>
                <span className={line.blocked ? 'text-muted line-through' : ''}>{rupees(line.line_total)}</span>
              </div>
              {line.blocked ? <p className="text-danger">{blockedText(line.blocked_reason)}</p> : null}
              {member.is_you ? <OwnLine line={line} busy={busy} onSet={(quantity) => onSet(line.dish_id, quantity)} /> : null}
            </li>
          ))}
        </ul>
      ) : (
        <p className="mt-1 text-sm text-muted">{member.is_you ? 'You haven’t added anything yet.' : 'Nothing added yet.'}</p>
      )}
    </li>
  )
}

const CONFIRM = {
  close: { question: 'Close this group order for everyone? Their dishes won’t be ordered.', yes: 'Yes, close it' },
  leave: { question: 'Leave this group order? Your dishes will be removed from it.', yes: 'Yes, leave' },
}

/** The second step for Close group and Leave, so one press never ends it. */
export function ConfirmEnd({ kind, loading, onYes, onNo }) {
  const text = CONFIRM[kind]
  return (
    <div className="mt-3 rounded-field border border-line bg-white p-3" role="group" aria-label={text.question}>
      <p className="text-sm font-semibold">{text.question}</p>
      <div className="mt-2 flex flex-wrap gap-2">
        <Button size="sm" variant="danger" onClick={onYes} loading={loading}>
          {text.yes}
        </Button>
        <Button size="sm" variant="secondary" onClick={onNo} disabled={loading} autoFocus>
          Keep the group order
        </Button>
      </div>
    </div>
  )
}

function GroupPanel() {
  const group = useGroupOrder()
  const view = group.group
  const host = isHost(view)
  const busy = group.pending !== null
  const [result, setResult] = useState(null)
  const [confirming, setConfirming] = useState(null)
  const until = clockTime(view.expires_at)

  async function act(action) {
    setResult(null)
    const outcome = await action()
    if (!outcome.ok && !outcome.skipped) setResult(outcome)
  }

  async function end(kind) {
    await act(kind === 'close' ? group.close : group.leave)
    setConfirming(null)
  }

  return (
    <>
      <p className="mt-1 text-sm text-muted">{until ? `Open until ${until}.` : 'Open.'} Everyone’s saved diet and allergies apply to every dish.</p>
      <div className="mt-3">
        <CopyCode code={view.code} />
      </div>
      <p className="mt-2 text-sm">{view.restaurant_name ? `From ${view.restaurant_name}` : 'No restaurant yet. The first dish added sets it.'}</p>
      <AddTargetToggle className="mt-3" />
      <ul className="mt-2 divide-y divide-line" aria-label="Members and their dishes">
        {view.members.map((member) => (
          <Member key={member.label} member={member} busy={busy} onSet={(dishId, quantity) => act(() => group.setQuantity(dishId, quantity))} />
        ))}
      </ul>
      <div className="flex items-center justify-between border-t border-line pt-3 font-bold">
        <span>Total</span>
        <span>{rupees(view.total)}</span>
      </div>
      <p className="mt-1 text-xs text-muted">Blocked dishes are not counted and are left out when the host moves the order. The host pays for the whole order.</p>
      <div className="mt-3 flex flex-wrap gap-2">
        {host ? (
          <>
            <Button size="sm" onClick={() => act(group.move)} loading={group.pending === 'move'} disabled={busy}>
              Move to cart
            </Button>
            <Button size="sm" variant="secondary" onClick={() => setConfirming('close')} disabled={busy || confirming !== null}>
              Close group
            </Button>
          </>
        ) : (
          <Button size="sm" variant="secondary" onClick={() => setConfirming('leave')} disabled={busy || confirming !== null}>
            Leave
          </Button>
        )}
      </div>
      {confirming ? (
        <ConfirmEnd kind={confirming} loading={group.pending === confirming} onYes={() => end(confirming)} onNo={() => setConfirming(null)} />
      ) : null}
      {result ? <ActionError result={result} /> : null}
      {group.pollNote ? (
        <p className="mt-2 text-xs text-muted" role="status">
          {group.pollNote}
        </p>
      ) : null}
    </>
  )
}

/**
 * The group order section at the top of the side panel (and of the phone sheet).
 * Not in a group: start or join. In an open group: the shared draft.
 */
export default function GroupSection() {
  const group = useGroupOrder()
  return (
    <section aria-labelledby="group-title" className="max-h-[40dvh] shrink-0 overflow-y-auto border-b border-line bg-surface/60 px-5 py-4 sm:px-6 lg:border-l">
      <h2 id="group-title" className="text-lg font-bold">
        Group order
      </h2>
      {group.status === 'loading' ? <div className="mt-2 h-16 animate-pulse rounded-card bg-brand-pale/50" aria-hidden="true" /> : null}
      {group.status === 'error' ? (
        <div className="mt-1 text-sm">
          <p className="text-muted">Couldn’t check for a group order.</p>
          <Button size="sm" variant="secondary" className="mt-2" onClick={group.retry}>
            Retry
          </Button>
        </div>
      ) : null}
      {group.status === 'none' ? <NotInGroup /> : null}
      {group.status === 'open' ? <GroupPanel /> : null}
      {group.notice ? <Notice notice={group.notice} onDismiss={group.clearNotice} /> : null}
    </section>
  )
}
