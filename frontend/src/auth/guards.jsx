import { Navigate, Outlet, useLocation } from 'react-router-dom'
import { useAuth } from './context.js'

/** Signed-in users only; others go to /login and come back afterwards. */
export function RequireAuth() {
  const { session } = useAuth()
  const location = useLocation()
  if (!session) return <Navigate to="/login" replace state={{ from: location.pathname }} />
  return <Outlet />
}

/** Login and registration: a signed-in user goes back where they were headed, or home. */
export function PublicOnly() {
  const { session } = useAuth()
  const location = useLocation()
  if (session) {
    const from = location.state?.from
    // Only a path on this site: "//host" would point at another one.
    const safe = typeof from === 'string' && from.startsWith('/') && !from.startsWith('//')
    return <Navigate to={safe ? from : '/'} replace />
  }
  return <Outlet />
}
