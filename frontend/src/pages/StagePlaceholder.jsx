import { Link } from 'react-router-dom'
import { useAuth } from '../auth/context.js'
import { BrandIcon, BrandLogo } from '../components/brand/Brand.jsx'
import Button from '../components/ui/Button.jsx'
import Card from '../components/ui/Card.jsx'

/**
 * Temporary stand-in for a screen built in a later stage. It states that plainly
 * and shows no sample data.
 */
export default function StagePlaceholder({ title, stage, message, links = [] }) {
  const { user, signOut } = useAuth()
  return (
    <div className="flex min-h-dvh flex-col">
      <header className="flex items-center justify-between gap-4 border-b border-line px-4 py-3 sm:px-8">
        <Link to="/" aria-label="Twiggy Genie home">
          <BrandLogo className="h-8 w-auto sm:h-9" />
        </Link>
        {user ? (
          <Button variant="secondary" size="sm" onClick={signOut}>
            Sign out
          </Button>
        ) : null}
      </header>
      <main className="flex flex-1 items-center justify-center px-4 py-10">
        <Card as="section" className="w-full max-w-md p-8 text-center" aria-labelledby="placeholder-title">
          <BrandIcon className="mx-auto size-16" />
          <h1 id="placeholder-title" className="mt-4 text-2xl font-bold sm:text-3xl">
            {title}
          </h1>
          <p className="mt-2 text-muted">{message ?? `This screen is built in Stage ${stage}.`}</p>
          {user?.email ? <p className="mt-4 text-sm text-muted">Signed in as {user.email}</p> : null}
          {links.length ? (
            <nav className="mt-6 flex flex-wrap justify-center gap-3" aria-label="Other screens">
              {links.map((link) => (
                <Link key={link.to} to={link.to} className="font-semibold text-brand-strong underline-offset-4 hover:underline">
                  {link.label}
                </Link>
              ))}
            </nav>
          ) : null}
        </Card>
      </main>
    </div>
  )
}
