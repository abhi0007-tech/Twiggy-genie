import { useState } from 'react'
import { ApiError } from '../api/client.js'
import { plainMessage } from '../api/messages.js'
import biryani from '../assets/biryani-hero.webp'
import { useAuth } from '../auth/context.js'
import usePageTitle from '../hooks/usePageTitle.js'
import AuthShell, { AuthCard, TextLink } from '../components/AuthShell.jsx'
import { BrandIcon } from '../components/brand/Brand.jsx'
import Alert from '../components/ui/Alert.jsx'
import Button from '../components/ui/Button.jsx'
import PasswordField from '../components/ui/PasswordField.jsx'
import TextField from '../components/ui/TextField.jsx'

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

/** Static example under the form. It is labelled as an example, not a live order. */
function ExampleChat() {
  return (
    <figure aria-label="Example conversation" className="space-y-3">
      <figcaption className="text-xs font-semibold uppercase tracking-wide text-muted">Example conversation</figcaption>
      <div className="flex justify-end">
        <p className="rounded-2xl rounded-br-md bg-brand-pale px-4 py-2.5 text-[15px]">Something spicy under ₹300</p>
      </div>
      <div className="flex items-end gap-2">
        <BrandIcon className="size-8 shrink-0" />
        <p className="rounded-2xl rounded-bl-md border border-line bg-surface px-4 py-2.5 text-[15px]">
          Found your perfect match.
        </p>
      </div>
    </figure>
  )
}

export default function LoginPage() {
  usePageTitle('Sign in')
  const { signIn, notice, clearNotice } = useAuth()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [errors, setErrors] = useState({})
  const [formError, setFormError] = useState(null)
  const [submitting, setSubmitting] = useState(false)

  async function submit(event) {
    event.preventDefault()
    if (submitting) return
    const found = {}
    if (!EMAIL.test(email.trim())) found.email = 'Enter your email address.'
    if (!password) found.password = 'Enter your password.'
    setErrors(found)
    setFormError(null)
    if (Object.keys(found).length) return
    clearNotice()
    setSubmitting(true)
    try {
      // On success the session changes and the route guard leaves this page.
      await signIn(email.trim(), password)
    } catch (error) {
      setSubmitting(false)
      if (error instanceof ApiError && error.fieldErrors && Object.keys(error.fieldErrors).length) {
        setErrors(error.fieldErrors)
      }
      setFormError(plainMessage(error, 'Sign-in failed. Please try again.'))
    }
  }

  return (
    <AuthShell
      headline={
        <>
          Good food.
          <br />
          Just a <span className="text-brand-strong">conversation</span> away.
        </>
      }
      photo={biryani}
      photoAlt="Illustration: a bowl of vegetable biryani with raita and a paneer curry"
      topLink={
        <>
          New here? <TextLink to="/register">Create account</TextLink>
        </>
      }
      below={<ExampleChat />}
    >
      <AuthCard title="Welcome back" subtitle="Sign in and let Genie handle the rest.">
        <form onSubmit={submit} noValidate className="space-y-4 short:space-y-3">
          {notice ? <Alert tone="info">{notice}</Alert> : null}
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
            autoComplete="current-password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            placeholder="Enter your password"
            error={errors.password}
          />
          <Button type="submit" size="lg" fullWidth loading={submitting}>
            {submitting ? 'Signing in…' : 'Sign in'}
          </Button>
        </form>
      </AuthCard>
    </AuthShell>
  )
}
