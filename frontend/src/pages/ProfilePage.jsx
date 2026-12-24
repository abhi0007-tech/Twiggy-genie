import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError } from '../api/client.js'
import { profileApi } from '../api/endpoints.js'
import { useAuth } from '../auth/context.js'
import usePageTitle from '../hooks/usePageTitle.js'
import { PageError, PageLoading } from '../components/PageStates.jsx'
import SimpleHeader from '../components/SimpleHeader.jsx'
import Alert from '../components/ui/Alert.jsx'
import Button from '../components/ui/Button.jsx'
import Card from '../components/ui/Card.jsx'
import AddressBook from '../profile/AddressBook.jsx'
import { fieldErrorsFrom, preferencesFromProfile, preferencesPayload } from '../profile/forms.js'
import PreferencesFields from '../profile/PreferencesFields.jsx'
import useProfileData from '../profile/useProfileData.js'

function PreferencesCard({ token, profile, onSaved }) {
  const [value, setValue] = useState(() => preferencesFromProfile(profile))
  const [errors, setErrors] = useState({})
  const [status, setStatus] = useState(null) // {tone, text}
  const [saving, setSaving] = useState(false)

  async function submit(event) {
    event.preventDefault()
    if (saving) return
    const { payload, errors: found } = preferencesPayload(value)
    setErrors(found)
    setStatus(null)
    if (!payload) return
    setSaving(true)
    try {
      const saved = await profileApi.save(token, payload)
      onSaved(saved)
      setValue(preferencesFromProfile(saved))
      setStatus({ tone: 'success', text: 'Preferences saved.' })
    } catch (error) {
      setErrors(fieldErrorsFrom(error))
      setStatus({ tone: 'error', text: error instanceof ApiError ? error.message : 'Saving failed. Please try again.' })
    } finally {
      setSaving(false)
    }
  }

  return (
    <Card as="section" className="p-6 sm:p-8" aria-label="Food preferences">
      <form onSubmit={submit} noValidate>
        <PreferencesFields value={value} onChange={setValue} errors={errors} disabled={saving} />
        <div className="mt-6 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-end">
          {status ? (
            <Alert tone={status.tone} className="sm:mr-auto">
              {status.text}
            </Alert>
          ) : null}
          <Button type="submit" loading={saving}>
            {saving ? 'Saving…' : 'Save preferences'}
          </Button>
        </div>
      </form>
    </Card>
  )
}

export default function ProfilePage() {
  usePageTitle('Profile & preferences')
  const { token, user, signOut } = useAuth()
  const data = useProfileData(token)

  return (
    <div className="flex min-h-dvh flex-col">
      <SimpleHeader>
        <Link to="/" className="font-semibold text-brand-strong underline-offset-4 hover:underline">
          Back to Genie
        </Link>
        <Button variant="secondary" size="sm" onClick={signOut}>
          Sign out
        </Button>
      </SimpleHeader>
      <div className="mx-auto w-full max-w-6xl px-5 pb-6 pt-2 sm:px-10">
        <h1 className="text-[clamp(28px,3.5vw,44px)] font-extrabold tracking-tight">Your profile</h1>
        {user?.email ? <p className="mt-1 text-muted">{user.email}</p> : null}
      </div>
      {data.status === 'loading' ? <PageLoading label="Loading your profile" /> : null}
      {data.status === 'error' ? <PageError title="Couldn't load your profile" error={data.error} onRetry={data.reload} /> : null}
      {data.status === 'ready' ? (
        <div className="mx-auto grid w-full max-w-6xl gap-6 px-5 pb-12 sm:px-10 lg:grid-cols-[minmax(0,1.45fr)_minmax(0,1fr)]">
          <PreferencesCard token={token} profile={data.profile} onSaved={data.setProfile} />
          <Card as="section" className="p-6 sm:p-8" aria-labelledby="addresses-title">
            <h2 id="addresses-title" className="text-xl font-bold sm:text-2xl">
              Delivery addresses
            </h2>
            <div className="mt-4">
              <AddressBook token={token} addresses={data.addresses} onChange={data.setAddresses} />
            </div>
          </Card>
        </div>
      ) : null}
    </div>
  )
}
