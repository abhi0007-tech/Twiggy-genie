import { useState } from 'react'
import { ApiError } from '../api/client.js'
import { plainMessage } from '../api/messages.js'
import thali from '../assets/thali-hero.webp'
import { useAuth } from '../auth/context.js'
import usePageTitle from '../hooks/usePageTitle.js'
import AuthShell, { AuthCard, TextLink } from '../components/AuthShell.jsx'
import Alert from '../components/ui/Alert.jsx'
import Button from '../components/ui/Button.jsx'
import PasswordField from '../components/ui/PasswordField.jsx'
import TextField from '../components/ui/TextField.jsx'

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

// The backend's registration takes only email and password (8-128 characters);
// it stores no name, so this form asks for none.
export default function RegisterPage() {
  usePageTitle('Create account')
  const { register } = useAuth()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [errors, setErrors] = useState({})
  const [formError, setFormError] = useState(null)
  const [submitting, setSubmitting] = useState(false)

  async function submit(event) {
    event.preventDefault()
    if (submitting) return
    const found = {}
    if (!EMAIL.test(email.trim())) found.email = 'Enter a valid email address.'
    if (password.length < 8) found.password = 'Use at least 8 characters.'
    else if (password.length > 128) found.password = 'Use 128 characters or fewer.'
    setErrors(found)
    setFormError(null)
    if (Object.keys(found).length) return
    setSubmitting(true)
    try {
      // On success the guard sends a new user (no profile yet) to onboarding.
      await register(email.trim(), password)
    } catch (error) {
      setSubmitting(false)
      if (error instanceof ApiError && error.status === 409) {
        setErrors({ email: error.message })
        return
      }
      if (error instanceof ApiError && Object.keys(error.fieldErrors).length) setErrors(error.fieldErrors)
      setFormError(plainMessage(error, 'Registration failed. Please try again.'))
    }
  }

  return (
    <AuthShell
      headline={
        <>
          Your table is <span className="text-brand-strong">waiting.</span>
        </>
      }
      subhead="Set up your account and let Genie find food that works for you."
      photo={thali}
      photoAlt="Illustration: a thali with dal, paneer curry, rice, rotis and chutneys"
      topLink={
        <>
          Already have an account? <TextLink to="/login">Sign in</TextLink>
        </>
      }
    >
      <AuthCard title="Create your account">
        <form onSubmit={submit} noValidate className="space-y-4 short:space-y-3">
          {formError ? <Alert tone="error">{formError}</Alert> : null}
          <TextField
            label="Email"
            type="email"
            autoComplete="email"
            inputMode="email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            placeholder="Enter your email"
            error={errors.email}
          />
          <PasswordField
            label="Password"
            autoComplete="new-password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            placeholder="Create a password"
            hint="At least 8 characters."
            error={errors.password}
          />
          <Button type="submit" size="lg" fullWidth loading={submitting}>
            {submitting ? 'Creating account…' : 'Create account'}
          </Button>
          <p className="text-center text-sm text-muted">Next: set your food preferences</p>
        </form>
      </AuthCard>
    </AuthShell>
  )
}
