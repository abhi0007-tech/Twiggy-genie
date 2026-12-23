import { useState } from 'react'
import { ApiError } from '../api/client.js'
import { addressApi } from '../api/endpoints.js'
import Alert from '../components/ui/Alert.jsx'
import Button from '../components/ui/Button.jsx'
import AddressFields from './AddressFields.jsx'
import { EMPTY_ADDRESS, addressForm, addressPayload, fieldErrorsFrom } from './forms.js'

function messageOf(error) {
  return error instanceof ApiError ? error.message : 'Something went wrong. Please try again.'
}

function AddressEditor({ initial, existing, onSave, onCancel, submitLabel }) {
  const [value, setValue] = useState(initial)
  const [errors, setErrors] = useState({})
  const [formError, setFormError] = useState(null)
  const [saving, setSaving] = useState(false)

  async function save() {
    if (saving) return
    const { payload, errors: found } = addressPayload(value, existing)
    setErrors(found)
    setFormError(null)
    if (!payload) return
    setSaving(true)
    try {
      await onSave(payload)
    } catch (error) {
      setSaving(false)
      setErrors(fieldErrorsFrom(error))
      setFormError(messageOf(error))
    }
  }

  return (
    <div className="space-y-4 rounded-field border border-line bg-white p-4">
      {formError ? <Alert tone="error">{formError}</Alert> : null}
      <AddressFields value={value} onChange={setValue} errors={errors} disabled={saving} />
      <div className="flex flex-wrap justify-end gap-2">
        <Button variant="secondary" onClick={onCancel} disabled={saving}>
          Cancel
        </Button>
        <Button onClick={save} loading={saving}>
          {submitLabel}
        </Button>
      </div>
    </div>
  )
}

/** The user's own saved addresses: add, edit and delete through /api/addresses. */
export default function AddressBook({ token, addresses, onChange }) {
  const [editing, setEditing] = useState(null) // address id, 'new' or null
  const [confirming, setConfirming] = useState(null)
  const [deleting, setDeleting] = useState(null)
  const [error, setError] = useState(null)
  const [saved, setSaved] = useState(null)

  async function create(payload) {
    const created = await addressApi.create(token, payload)
    onChange([...addresses, created])
    setEditing(null)
    setSaved('Address added.')
  }

  async function update(id, payload) {
    const updated = await addressApi.update(token, id, payload)
    onChange(addresses.map((item) => (item.id === id ? updated : item)))
    setEditing(null)
    setSaved('Address updated.')
  }

  async function remove(id) {
    setDeleting(id)
    setError(null)
    setSaved(null)
    try {
      await addressApi.remove(token, id)
      onChange(addresses.filter((item) => item.id !== id))
      setSaved('Address deleted.')
    } catch (failure) {
      // HTTP 409: the address is used by a past order or preview and is kept.
      setError(messageOf(failure))
    } finally {
      setDeleting(null)
      setConfirming(null)
    }
  }

  const begin = (target) => {
    setEditing(target)
    setConfirming(null)
    setError(null)
    setSaved(null)
  }

  return (
    <div className="space-y-3">
      {error ? <Alert tone="error">{error}</Alert> : null}
      {saved ? <Alert tone="success">{saved}</Alert> : null}
      {addresses.length === 0 && editing !== 'new' ? (
        <Alert tone="warning">No saved address yet. Genie needs one before it can search menus or place an order.</Alert>
      ) : null}
      <ul className="space-y-3">
        {addresses.map((item) =>
          editing === item.id ? (
            <li key={item.id}>
              <AddressEditor
                initial={addressForm(item)}
                existing={item}
                submitLabel="Save address"
                onCancel={() => setEditing(null)}
                onSave={(payload) => update(item.id, payload)}
              />
            </li>
          ) : (
            <li key={item.id} className="rounded-field border border-line bg-white px-4 py-3">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="font-semibold">{item.label}</p>
                  <p className="break-words text-sm text-muted">{[item.address_line, item.city].filter(Boolean).join(', ')}</p>
                </div>
                {confirming === item.id ? (
                  <div className="flex gap-2">
                    <Button size="sm" variant="secondary" onClick={() => setConfirming(null)} disabled={deleting === item.id}>
                      Keep
                    </Button>
                    <Button size="sm" variant="danger" onClick={() => remove(item.id)} loading={deleting === item.id}>
                      Delete
                    </Button>
                  </div>
                ) : (
                  <div className="flex gap-1">
                    <Button size="sm" variant="ghost" onClick={() => begin(item.id)} aria-label={`Edit ${item.label}`}>
                      Edit
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => {
                        setConfirming(item.id)
                        setSaved(null)
                      }}
                      aria-label={`Delete ${item.label}`}
                    >
                      Delete
                    </Button>
                  </div>
                )}
              </div>
              {confirming === item.id ? <p className="mt-2 text-sm text-danger">Delete this address?</p> : null}
            </li>
          ),
        )}
      </ul>
      {editing === 'new' ? (
        <AddressEditor initial={EMPTY_ADDRESS} submitLabel="Add address" onCancel={() => setEditing(null)} onSave={create} />
      ) : (
        <Button variant="secondary" onClick={() => begin('new')}>
          Add address
        </Button>
      )}
    </div>
  )
}
