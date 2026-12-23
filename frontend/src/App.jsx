import { BrowserRouter, Route, Routes } from 'react-router-dom'
import AuthProvider from './auth/AuthProvider.jsx'
import { PublicOnly, RequireAuth } from './auth/guards.jsx'
import ErrorBoundary from './components/ErrorBoundary.jsx'
import StagePlaceholder from './pages/StagePlaceholder.jsx'

// The nine design references are states inside these few routes, not nine pages.
export default function App() {
  return (
    <ErrorBoundary>
      <AuthProvider>
        <BrowserRouter>
          <Routes>
            <Route element={<PublicOnly />}>
              <Route
                path="/login"
                element={<StagePlaceholder title="Sign in" stage={2} links={[{ to: '/register', label: 'Create account' }]} />}
              />
              <Route
                path="/register"
                element={<StagePlaceholder title="Create account" stage={2} links={[{ to: '/login', label: 'Sign in' }]} />}
              />
            </Route>
            <Route element={<RequireAuth />}>
              <Route path="/" element={<StagePlaceholder title="Genie workspace" stage={3} />} />
              <Route path="/onboarding" element={<StagePlaceholder title="Make Genie yours" stage={2} />} />
              <Route path="/profile" element={<StagePlaceholder title="Profile" stage={2} />} />
            </Route>
            <Route path="*" element={<StagePlaceholder title="Page not found" message="That page doesn't exist." links={[{ to: '/', label: 'Go home' }]} />} />
          </Routes>
        </BrowserRouter>
      </AuthProvider>
    </ErrorBoundary>
  )
}
