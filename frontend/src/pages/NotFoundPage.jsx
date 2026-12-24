import { Link } from 'react-router-dom'
import { useAuth } from '../auth/context.js'
import { BrandIcon } from '../components/brand/Brand.jsx'
import SimpleHeader from '../components/SimpleHeader.jsx'
import Card from '../components/ui/Card.jsx'
import usePageTitle from '../hooks/usePageTitle.js'

/** Any unknown address. Points back to the app, or to sign-in when signed out. */
export default function NotFoundPage() {
  usePageTitle('Page not found')
  const { user } = useAuth()
  return (
    <div className="flex min-h-dvh flex-col">
      <SimpleHeader />
      <main className="flex flex-1 items-center justify-center px-4 pb-[max(2.5rem,env(safe-area-inset-bottom))] pt-6">
        <Card as="section" className="w-full max-w-md p-6 text-center sm:p-8" aria-labelledby="not-found-title">
          <BrandIcon className="mx-auto size-16" />
          <h1 id="not-found-title" className="mt-4 text-2xl font-bold sm:text-3xl">
            We couldn't find that page
          </h1>
          <p className="mt-2 text-muted">The link may be old, or the address may have a typo. Nothing in your cart or orders has changed.</p>
          <Link
            to={user ? '/' : '/login'}
            className="mt-6 inline-flex min-h-11 items-center justify-center rounded-field bg-brand-strong px-5 font-semibold text-white hover:bg-brand-deep"
          >
            {user ? 'Back to Twiggy Genie' : 'Go to sign in'}
          </Link>
        </Card>
      </main>
    </div>
  )
}
