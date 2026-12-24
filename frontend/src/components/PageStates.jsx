import { plainMessage } from '../api/messages.js'
import Alert from './ui/Alert.jsx'
import Button from './ui/Button.jsx'
import Spinner from './ui/Spinner.jsx'

export function PageLoading({ label }) {
  return (
    <div className="flex flex-1 items-center justify-center py-24 text-brand-strong">
      <Spinner label={label} className="size-8" />
    </div>
  )
}

export function PageError({ title, error, onRetry }) {
  return (
    <div className="flex flex-1 items-center justify-center px-5 py-24">
      <Alert
        tone="error"
        title={title}
        className="w-full max-w-md"
        action={
          onRetry ? (
            <Button size="sm" variant="secondary" onClick={onRetry}>
              Retry
            </Button>
          ) : null
        }
      >
        {plainMessage(error, 'Please try again.')}
      </Alert>
    </div>
  )
}
