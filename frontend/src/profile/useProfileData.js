import { useCallback, useEffect, useState } from 'react'
import { addressApi, profileApi } from '../api/endpoints.js'

/** Loads the saved profile (null if none yet) and the user's own addresses. */
export default function useProfileData(token) {
  const [state, setState] = useState({ status: 'loading', profile: null, addresses: [], error: null })
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let current = true
    Promise.all([profileApi.get(token), addressApi.list(token)]).then(
      ([profile, addresses]) => current && setState({ status: 'ready', profile, addresses, error: null }),
      (error) => current && setState((previous) => ({ ...previous, status: 'error', error })),
    )
    return () => {
      current = false
    }
  }, [token, attempt])

  const reload = useCallback(() => {
    setState((previous) => ({ ...previous, status: 'loading' }))
    setAttempt((value) => value + 1)
  }, [])
  const setAddresses = useCallback((addresses) => setState((previous) => ({ ...previous, addresses })), [])
  const setProfile = useCallback((profile) => setState((previous) => ({ ...previous, profile })), [])

  return { ...state, reload, setAddresses, setProfile }
}
