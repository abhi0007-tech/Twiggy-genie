import { useCallback, useEffect, useMemo, useState } from 'react'
import { setUnauthorizedHandler } from '../api/client.js'
import { authApi } from '../api/endpoints.js'
import { AuthContext } from './context.js'
import { clearSession, loadSession, saveSession, sessionFromTokens } from './session.js'

const EXPIRED = 'Your session has ended. Please sign in again.'

export default function AuthProvider({ children }) {
  const [session, setSession] = useState(loadSession)
  const [notice, setNotice] = useState(null)

  const end = useCallback((message) => {
    clearSession()
    setSession(null)
    setNotice(message)
  }, [])

  // Any authenticated request that gets HTTP 401 ends the session.
  useEffect(() => {
    setUnauthorizedHandler(() => end(EXPIRED))
    return () => setUnauthorizedHandler(null)
  }, [end])

  // Sign out when the token expires, even if no request is made.
  useEffect(() => {
    if (!session) return undefined
    const remaining = session.expiresAt - Date.now()
    if (remaining <= 0) {
      end(EXPIRED)
      return undefined
    }
    const timer = setTimeout(() => end(EXPIRED), remaining)
    return () => clearTimeout(timer)
  }, [session, end])

  const start = useCallback((tokens) => {
    const next = sessionFromTokens(tokens)
    saveSession(next)
    setNotice(null)
    setSession(next)
  }, [])

  const signIn = useCallback(async (email, password) => start(await authApi.login(email, password)), [start])
  const register = useCallback(async (email, password) => start(await authApi.register(email, password)), [start])
  const signOut = useCallback(() => end(null), [end])
  const clearNotice = useCallback(() => setNotice(null), [])

  const value = useMemo(
    () => ({
      session,
      token: session?.token ?? null,
      user: session?.user ?? null,
      signIn,
      register,
      signOut,
      notice,
      clearNotice,
    }),
    [session, signIn, register, signOut, notice, clearNotice],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
