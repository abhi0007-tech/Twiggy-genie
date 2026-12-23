import { createContext, useContext } from 'react'

export const AuthContext = createContext(null)

/**
 * @returns {{session: import('./session.js').Session|null, token: string|null,
 *   user: import('../api/contract.js').User|null, signIn: (email: string, password: string) => Promise<void>,
 *   register: (email: string, password: string) => Promise<void>, signOut: () => void,
 *   notice: string|null, clearNotice: () => void}}
 */
export function useAuth() {
  const value = useContext(AuthContext)
  if (!value) throw new Error('useAuth must be used inside <AuthProvider>.')
  return value
}
