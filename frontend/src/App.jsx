import { BrowserRouter, Route, Routes } from 'react-router-dom'
import AuthProvider from './auth/AuthProvider.jsx'
import { PublicOnly, RequireAuth } from './auth/guards.jsx'
import ErrorBoundary from './components/ErrorBoundary.jsx'
import LoginPage from './pages/LoginPage.jsx'
import OnboardingPage from './pages/OnboardingPage.jsx'
import ProfilePage from './pages/ProfilePage.jsx'
import RegisterPage from './pages/RegisterPage.jsx'
import StagePlaceholder from './pages/StagePlaceholder.jsx'
import OnboardingGate from './profile/OnboardingGate.jsx'

// The nine design references are states inside these few routes, not nine pages.
export default function App() {
  return (
    <ErrorBoundary>
      <AuthProvider>
        <BrowserRouter>
          <Routes>
            <Route element={<PublicOnly />}>
              <Route path="/login" element={<LoginPage />} />
              <Route path="/register" element={<RegisterPage />} />
            </Route>
            <Route element={<RequireAuth />}>
              <Route element={<OnboardingGate />}>
                <Route
                  path="/"
                  element={<StagePlaceholder title="Genie workspace" stage={3} links={[{ to: '/profile', label: 'Your profile' }]} />}
                />
              </Route>
              <Route path="/onboarding" element={<OnboardingPage />} />
              <Route path="/profile" element={<ProfilePage />} />
            </Route>
            <Route path="*" element={<StagePlaceholder title="Page not found" message="That page doesn't exist." links={[{ to: '/', label: 'Go home' }]} />} />
          </Routes>
        </BrowserRouter>
      </AuthProvider>
    </ErrorBoundary>
  )
}
