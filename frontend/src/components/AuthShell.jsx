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
      <header className="flex items-center justify-between gap-4 px-5 pt-[max(1rem,env(safe-area-inset-top))] sm:px-10 sm:pt-[max(1.5rem,env(safe-area-inset-top))]">
        <Link to="/login" aria-label="Twiggy Genie">
          <BrandLogo className="h-7 w-auto sm:h-9" />
        </Link>
        <p className="text-right text-sm sm:text-base">{topLink}</p>
      </header>

      <main className="grid flex-1 content-start lg:content-normal lg:grid-cols-[minmax(0,1.45fr)_minmax(0,1fr)]">
        <section className="flex min-h-0 flex-col pt-5 short:pt-3 sm:pt-8" aria-labelledby="auth-headline">
          <div className="px-5 sm:px-10">
            <h1 id="auth-headline" className="text-[clamp(30px,4.6vw,76px)] font-extrabold leading-[0.98] tracking-tight">
              {headline}
            </h1>
            {subhead ? <p className="mt-3 max-w-xl text-base text-muted short:mt-2 sm:text-lg">{subhead}</p> : null}
          </div>
          <figure className="relative order-last mt-8 hidden min-h-48 flex-1 sm:block lg:min-h-0">
            <img
              src={photo}
              alt={photoAlt}
              className="absolute inset-0 h-full w-full max-w-[1000px] rounded-tr-[55%_60%] object-cover object-center"
            />
            <figcaption className="sr-only">Illustration, not a photo of a menu item.</figcaption>
          </figure>
        </section>

        <div className="px-5 pb-6 pt-5 short:pb-4 short:pt-3 sm:px-10 sm:pb-8 sm:pt-8">
          <div className="mx-auto w-full max-w-md lg:mx-0 lg:ml-auto">
            {children}
            {/* The example conversation is decorative; it is left out when the screen is too short for it. */}
            {below ? <div className="mt-6 [@media(max-height:760px)]:hidden">{below}</div> : null}
          </div>
        </div>
      </main>
    </div>
  )
}

/** The card that holds an auth form, with the short orange accent bar. */
export function AuthCard({ title, subtitle, children }) {
  return (
    <section className="rounded-[20px] border border-line bg-surface/80 p-5 short:p-4 sm:p-8" aria-labelledby="auth-card-title">
      <div className="h-1.5 w-14 rounded-full bg-brand" aria-hidden="true" />
      <h2 id="auth-card-title" className="mt-4 text-[26px] font-extrabold tracking-tight short:mt-3 sm:mt-5 sm:text-4xl">
        {title}
      </h2>
      {subtitle ? <p className="mt-1.5 text-muted">{subtitle}</p> : null}
      <div className="mt-5 short:mt-4">{children}</div>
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
