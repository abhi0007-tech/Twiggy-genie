// The access token lives in sessionStorage (cleared with the tab) and is never logged.
// The backend issues 30-minute tokens with no refresh endpoint, so an expired
// session means signing in again.
const KEY = 'twiggy-genie.session'
// Treat a token as expired slightly early so a request never races its expiry.
const EXPIRY_MARGIN_MS = 15_000

/** @typedef {{token: string, expiresAt: number, user: import('../api/contract.js').User}} Session */

/** @param {import('../api/contract.js').AuthTokens} tokens @returns {Session} */
export function sessionFromTokens(tokens) {
  return {
    token: tokens.access_token,
    expiresAt: Date.now() + tokens.expires_in * 1000 - EXPIRY_MARGIN_MS,
    user: { id: tokens.user.id, email: tokens.user.email },
  }
}

/** @returns {Session|null} */
export function loadSession() {
  try {
    const stored = JSON.parse(sessionStorage.getItem(KEY) ?? 'null')
    if (stored && typeof stored.token === 'string' && stored.expiresAt > Date.now() && stored.user?.id) return stored
  } catch {
    // A corrupt entry is treated as signed out.
  }
  sessionStorage.removeItem(KEY)
  return null
}

/** @param {Session} session */
export function saveSession(session) {
  sessionStorage.setItem(KEY, JSON.stringify(session))
}

export function clearSession() {
  sessionStorage.removeItem(KEY)
}
