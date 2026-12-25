import { useEffect, useRef } from 'react'
import { BrandIcon } from '../components/brand/Brand.jsx'
import Spinner from '../components/ui/Spinner.jsx'
import useReadAloud from '../voice/useReadAloud.js'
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

/** Read one Genie message aloud, only when pressed; press again to stop. */
function ReadAloud({ id, text, reader }) {
  if (!reader?.supported || !text) return null
  const reading = reader.readingId === id
  return (
    <button
      type="button"
      onClick={() => (reading ? reader.stop() : reader.read(id, text))}
      aria-pressed={reading}
      className="mt-1 inline-flex min-h-9 items-center gap-1.5 rounded-field px-2 text-xs font-semibold text-muted hover:bg-brand-pale hover:text-brand-deep pointer-coarse:min-h-11"
    >
      <svg viewBox="0 0 20 20" className="size-4" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
        {reading ? (
          <rect x="5.5" y="5.5" width="9" height="9" rx="1.5" />
        ) : (
          <path d="M3.5 8v4h3l4 3.5v-11l-4 3.5h-3ZM13.5 7.5a3.5 3.5 0 0 1 0 5M15.5 5.5a6.5 6.5 0 0 1 0 9" strokeLinecap="round" strokeLinejoin="round" />
        )}
      </svg>
      {reading ? 'Stop reading' : 'Read aloud'}
    </button>
  )
}

/** The result of Confirm or Decline, in plain words. */
function Notice({ id, tone, text, reader }) {
  return (
    <li className="flex items-start gap-3">
      <BrandIcon className="mt-0.5 size-9 shrink-0" />
      <div className="min-w-0">
        <p role={tone === 'error' ? 'alert' : undefined} className={`rounded-field border px-3 py-2 text-[15px] ${NOTICE_TONES[tone] ?? NOTICE_TONES.info}`}>
          <span className="sr-only">Genie: </span>
          {text}
        </p>
        <ReadAloud id={id} text={text} reader={reader} />
      </div>
    </li>
  )
}

function GenieMessage({ id, turn, approval, reader }) {
  return (
    <li className="flex items-start gap-3">
      <BrandIcon className="mt-0.5 size-9 shrink-0" />
      <div className="min-w-0 flex-1">
        <span className="sr-only">Genie: </span>
        <ToolTrace steps={turn.trace} />
        {turn.text ? <p className="whitespace-pre-wrap break-words text-[15px] leading-relaxed">{turn.text}</p> : null}
        {turn.status !== 'running' ? <ReadAloud id={id} text={turn.text} reader={reader} /> : null}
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
  const reader = useReadAloud()
  useEffect(() => {
    end.current?.scrollIntoView({ block: 'end' })
  }, [messages])

  return (
    <div className="mx-auto w-full max-w-3xl px-4 py-6 sm:px-6">
      <ol role="log" aria-label="Conversation with Genie" aria-live="polite" aria-relevant="additions" className="space-y-6">
        {messages.map((message) => {
          if (message.role === 'user') return <UserMessage key={message.id} text={message.text} />
          if (message.role === 'notice') {
            return <Notice key={message.id} id={message.id} tone={message.tone} text={message.text} reader={reader} />
          }
          return <GenieMessage key={message.id} id={message.id} turn={message.turn} approval={approval} reader={reader} />
        })}
      </ol>
      <p className="sr-only" role="status">
        {running ? 'Genie is working on your message.' : ''}
      </p>
      <div ref={end} />
    </div>
  )
}
