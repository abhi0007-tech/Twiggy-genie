import { useEffect, useRef } from 'react'
import { BrandIcon } from '../components/brand/Brand.jsx'
import Spinner from '../components/ui/Spinner.jsx'
import ApprovalCard from './ApprovalCard.jsx'
import ToolTrace from './ToolTrace.jsx'

// Message text is rendered as React text children only, so any HTML or markup a
// message contains is escaped and shown as plain characters.

function UserMessage({ text }) {
  return (
    <li className="flex justify-end">
      <p className="max-w-[85%] whitespace-pre-wrap break-words rounded-2xl rounded-br-md bg-brand-pale px-4 py-2.5 text-[15px]">
        <span className="sr-only">You said: </span>
        {text}
      </p>
    </li>
  )
}

function WarningsCard({ lines }) {
  return (
    <ul className="mt-3 space-y-2" aria-label="Please check before ordering">
      {lines.map((line) => (
        <li key={line} className="rounded-field border border-warning/30 bg-warning-pale px-3 py-2 text-sm text-warning">
          {line}
        </li>
      ))}
    </ul>
  )
}

const NOTICE_TONES = {
  success: 'border-success/30 bg-success-pale text-success',
  info: 'border-line bg-surface text-ink',
  warning: 'border-warning/30 bg-warning-pale text-warning',
  error: 'border-danger/30 bg-danger-pale text-danger',
}

/** The result of Confirm or Decline, in plain words. */
function Notice({ tone, text }) {
  return (
    <li className="flex items-start gap-3">
      <BrandIcon className="mt-0.5 size-9 shrink-0" />
      <p role={tone === 'error' ? 'alert' : undefined} className={`rounded-field border px-3 py-2 text-[15px] ${NOTICE_TONES[tone] ?? NOTICE_TONES.info}`}>
        <span className="sr-only">Genie: </span>
        {text}
      </p>
    </li>
  )
}

function GenieMessage({ turn, approval }) {
  return (
    <li className="flex items-start gap-3">
      <BrandIcon className="mt-0.5 size-9 shrink-0" />
      <div className="min-w-0 flex-1">
        <span className="sr-only">Genie: </span>
        <ToolTrace steps={turn.trace} />
        {turn.text ? <p className="whitespace-pre-wrap break-words text-[15px] leading-relaxed">{turn.text}</p> : null}
        {turn.status === 'running' && !turn.text ? (
          <p className="inline-flex items-center gap-2 text-sm text-muted">
            <Spinner className="size-4 text-brand-strong" />
            Genie is working on it…
          </p>
        ) : null}
        {turn.cards.map((card, index) =>
          card.kind === 'approval' ? (
            <ApprovalCard
              key={index}
              event={card.event}
              active={card.event === approval.active}
              deciding={approval.deciding}
              onConfirm={approval.onConfirm}
              onDecline={approval.onDecline}
            />
          ) : (
            <WarningsCard key={index} lines={card.lines} />
          ),
        )}
        {turn.error ? (
          <p role="alert" className="mt-2 rounded-field border border-danger/30 bg-danger-pale px-3 py-2 text-sm text-danger">
            {turn.error}
          </p>
        ) : null}
      </div>
    </li>
  )
}

export default function ChatThread({ messages, running, approval }) {
  const end = useRef(null)
  useEffect(() => {
    end.current?.scrollIntoView({ block: 'end' })
  }, [messages])

  return (
    <div className="mx-auto w-full max-w-3xl px-4 py-6 sm:px-6">
      <ol role="log" aria-label="Conversation with Genie" aria-live="polite" aria-relevant="additions" className="space-y-6">
        {messages.map((message) => {
          if (message.role === 'user') return <UserMessage key={message.id} text={message.text} />
          if (message.role === 'notice') return <Notice key={message.id} tone={message.tone} text={message.text} />
          return <GenieMessage key={message.id} turn={message.turn} approval={approval} />
        })}
      </ol>
      <p className="sr-only" role="status">
        {running ? 'Genie is working on your message.' : ''}
      </p>
      <div ref={end} />
    </div>
  )
}
