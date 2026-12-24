import { useEffect, useState } from 'react'
import { Navigate, Outlet } from 'react-router-dom'
import { profileApi } from '../api/endpoints.js'
import { plainMessage } from '../api/messages.js'
import { useAuth } from '../auth/context.js'
import Alert from '../components/ui/Alert.jsx'
import Button from '../components/ui/Button.jsx'
import Spinner from '../components/ui/Spinner.jsx'
import { onboardingSkipped } from './onboarding.js'

/**
 * Before the workspace: a user with no saved profile (a new account) goes to
 * onboarding, unless they chose "Skip for now" in this tab.
 */
export default function OnboardingGate() {
  const { token, user } = useAuth()
  const [state, setState] = useState({ status: 'loading' })
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let current = true
    profileApi.get(token).then(
      (profile) => current && setState({ status: 'ready', hasProfile: profile !== null }),
      (error) => current && setState({ status: 'error', message: plainMessage(error, 'Please try again.') }),
    )
    return () => {
      current = false
    }
  }, [token, attempt])

  if (state.status === 'loading') {
    return (
      <div className="flex min-h-dvh items-center justify-center text-brand-strong">
        <Spinner label="Loading your profile" className="size-8" />
      </div>
    )
  }
  if (state.status === 'error') {
    return (
      <div className="flex min-h-dvh items-center justify-center px-5">
        <Alert
          tone="error"
          title="Couldn't load your profile"
          className="w-full max-w-md"
          action={
            <Button
              size="sm"
              variant="secondary"
              onClick={() => {
                setState({ status: 'loading' })
                setAttempt((value) => value + 1)
              }}
            >
              Retry
            </Button>
          }
        >
          {state.message}
        </Alert>
      </div>
    )
  }
  if (!state.hasProfile && !onboardingSkipped(user.id)) return <Navigate to="/onboarding" replace />
  return <Outlet />
}
