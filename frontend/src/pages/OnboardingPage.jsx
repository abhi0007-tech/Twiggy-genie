import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ApiError } from '../api/client.js'
import { addressApi, profileApi } from '../api/endpoints.js'
import { useAuth } from '../auth/context.js'
import usePageTitle from '../hooks/usePageTitle.js'
import { PageError, PageLoading } from '../components/PageStates.jsx'
import SimpleHeader from '../components/SimpleHeader.jsx'
import Alert from '../components/ui/Alert.jsx'
import Button from '../components/ui/Button.jsx'
import Card from '../components/ui/Card.jsx'
import AddressFields from '../profile/AddressFields.jsx'
import { EMPTY_ADDRESS, addressPayload, fieldErrorsFrom, isBlankAddress, preferencesFromProfile, preferencesPayload } from '../profile/forms.js'
import { markOnboardingSkipped } from '../profile/onboarding.js'
import PreferencesFields from '../profile/PreferencesFields.jsx'
import useProfileData from '../profile/useProfileData.js'

function OnboardingForm({ token, profile, addresses }) {
  const navigate = useNavigate()
  const [preferences, setPreferences] = useState(() => preferencesFromProfile(profile))
  const [address, setAddress] = useState(EMPTY_ADDRESS)
  const [errors, setErrors] = useState({ preferences: {}, address: {} })
  const [formError, setFormError] = useState(null)
  const [saving, setSaving] = useState(false)
  const needsAddress = addresses.length === 0
  const addressBlank = isBlankAddress(address)

  async function submit(event) {
    event.preventDefault()
    if (saving) return
    const prefs = preferencesPayload(preferences)
    const place = needsAddress && !addressBlank ? addressPayload(address) : { errors: {} }
    setErrors({ preferences: prefs.errors, address: place.errors })
    setFormError(null)
    if (!prefs.payload || Object.keys(place.errors).length) {
      setFormError('Please check the highlighted fields.')
      return
    }
    setSaving(true)
    let step = 'preferences'
    try {
      await profileApi.save(token, prefs.payload)
      if (place.payload) {
        step = 'address'
        await addressApi.create(token, place.payload)
      }
      navigate('/', { replace: true })
    } catch (error) {
      setSaving(false)
      const fields = fieldErrorsFrom(error)
      setErrors(step === 'preferences' ? { preferences: fields, address: {} } : { preferences: {}, address: fields })
      const message = error instanceof ApiError ? error.message : 'Saving failed. Please try again.'
      setFormError(step === 'address' ? `Your preferences are saved, but the address was not: ${message}` : message)
    }
  }

  return (
    <form onSubmit={submit} noValidate className="mx-auto w-full max-w-6xl px-5 pb-12 sm:px-10">
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1.45fr)_minmax(0,1fr)]">
        <Card as="section" className="p-6 sm:p-8" aria-label="Food preferences">
          <PreferencesFields value={preferences} onChange={setPreferences} errors={errors.preferences} disabled={saving} />
        </Card>
        <Card as="section" className="p-6 sm:p-8" aria-labelledby="delivery-title">
          <h2 id="delivery-title" className="text-xl font-bold sm:text-2xl">
            Delivery address
          </h2>
          {needsAddress ? (
            <div className="mt-4">
              <AddressFields value={address} onChange={setAddress} errors={errors.address} disabled={saving} />
              {addressBlank ? (
                <Alert tone="warning" className="mt-4">
                  Without an address, Genie can't search menus or place orders. You can add one later in your profile.
                </Alert>
              ) : null}
            </div>
          ) : (
            <ul className="mt-4 space-y-2">
              {addresses.map((item) => (
                <li key={item.id} className="rounded-field border border-line bg-white px-4 py-3">
                  <p className="font-semibold">{item.label}</p>
                  <p className="text-sm text-muted">{[item.address_line, item.city].filter(Boolean).join(', ')}</p>
                </li>
              ))}
              <li className="pt-1 text-sm text-muted">Manage addresses later from your profile.</li>
            </ul>
          )}
        </Card>
      </div>
      <div className="mt-6 flex flex-col items-stretch gap-3 sm:flex-row sm:items-center sm:justify-end">
        {formError ? (
          <Alert tone="error" className="sm:mr-auto">
            {formError}
          </Alert>
        ) : null}
        <Button type="submit" size="lg" loading={saving}>
          {saving ? 'Saving…' : 'Save & start chatting'}
        </Button>
      </div>
    </form>
  )
}

export default function OnboardingPage() {
  usePageTitle('Set up your profile')
  const { token, user } = useAuth()
  const navigate = useNavigate()
  const data = useProfileData(token)

  function skip() {
    markOnboardingSkipped(user.id)
    navigate('/', { replace: true })
  }

  return (
    <div className="flex min-h-dvh flex-col">
      <SimpleHeader>
        <Button variant="ghost" size="sm" onClick={skip} aria-describedby="skip-note">
          Skip for now
        </Button>
      </SimpleHeader>
      <div className="px-5 pb-8 pt-2 text-center sm:px-10">
        <h1 className="text-[clamp(32px,4.5vw,56px)] font-extrabold tracking-tight">
          Make Genie <span className="text-brand-strong">yours.</span>
        </h1>
        <p className="mt-2 text-lg text-muted">Tell us what matters when you order.</p>
        <p id="skip-note" className="mx-auto mt-2 max-w-xl text-sm text-muted">
          You can skip this, but Genie can't search or take orders until your preferences and an address are saved.
        </p>
      </div>
      {data.status === 'loading' ? <PageLoading label="Loading your profile" /> : null}
      {data.status === 'error' ? <PageError title="Couldn't load your profile" error={data.error} onRetry={data.reload} /> : null}
      {data.status === 'ready' ? <OnboardingForm token={token} profile={data.profile} addresses={data.addresses} /> : null}
    </div>
  )
}
