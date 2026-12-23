// Remembers, for this tab only, that a user chose "Skip for now", so the
// workspace does not keep sending them back to onboarding.
const KEY = 'twiggy-genie.onboarding-skipped'

export function markOnboardingSkipped(userId) {
  sessionStorage.setItem(KEY, userId)
}

export function onboardingSkipped(userId) {
  return sessionStorage.getItem(KEY) === userId
}
