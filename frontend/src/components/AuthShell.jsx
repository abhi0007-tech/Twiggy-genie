import { Link } from 'react-router-dom'
import { BrandLogo } from './brand/Brand.jsx'

/**
 * Split editorial layout for sign-in and registration: headline and an
 * arch-cropped illustration on the left, the form card on the right. On phones
 * the form comes right after the headline and the photo shrinks below it.
 */
export default function AuthShell({ headline, subhead, photo, photoAlt, topLink, children, below }) {
  return (
    <div className="flex min-h-dvh flex-col overflow-x-hidden">
      <header className="flex items-center justify-between gap-4 px-5 pt-[max(1.25rem,env(safe-area-inset-top))] sm:px-10 sm:pt-[max(1.75rem,env(safe-area-inset-top))]">
        <Link to="/login" aria-label="Twiggy Genie">
          <BrandLogo className="h-8 w-auto sm:h-10" />
        </Link>
        <p className="text-right text-sm sm:text-base">{topLink}</p>
      </header>

      <main className="grid flex-1 lg:grid-cols-[minmax(0,1.45fr)_minmax(0,1fr)]">
        <section className="flex flex-col pt-8 lg:pt-12" aria-labelledby="auth-headline">
          <div className="px-5 sm:px-10">
            <h1 id="auth-headline" className="text-[clamp(38px,5vw,80px)] font-extrabold leading-[0.98] tracking-tight">
              {headline}
            </h1>
            {subhead ? <p className="mt-4 max-w-xl text-base text-muted sm:text-lg">{subhead}</p> : null}
          </div>
          <figure className="order-last mt-8 hidden flex-1 sm:block lg:mt-10">
            <img
              src={photo}
              alt={photoAlt}
              className="h-full max-h-[620px] min-h-64 w-full max-w-[1000px] rounded-tr-[55%_60%] object-cover object-center"
            />
            <figcaption className="sr-only">Illustration, not a photo of a menu item.</figcaption>
          </figure>
        </section>

        <div className="px-5 pb-10 pt-8 sm:px-10 lg:pt-12">
          <div className="mx-auto w-full max-w-md lg:mx-0 lg:ml-auto">
            {children}
            {below ? <div className="mt-8">{below}</div> : null}
          </div>
        </div>
      </main>
    </div>
  )
}

/** The card that holds an auth form, with the short orange accent bar. */
export function AuthCard({ title, subtitle, children }) {
  return (
    <section className="rounded-[20px] border border-line bg-surface/80 p-6 sm:p-10" aria-labelledby="auth-card-title">
      <div className="h-1.5 w-14 rounded-full bg-brand" aria-hidden="true" />
      <h2 id="auth-card-title" className="mt-6 text-3xl font-extrabold tracking-tight sm:text-4xl">
        {title}
      </h2>
      {subtitle ? <p className="mt-2 text-muted">{subtitle}</p> : null}
      <div className="mt-6">{children}</div>
    </section>
  )
}

export function TextLink({ to, children }) {
  return (
    <Link to={to} className="font-semibold text-brand-strong underline underline-offset-4 hover:text-brand-deep">
      {children}
    </Link>
  )
}
