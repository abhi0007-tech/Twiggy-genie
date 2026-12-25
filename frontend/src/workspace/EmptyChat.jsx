import { Link } from 'react-router-dom'
import { ALLERGENS, DIETS } from '../api/contract.js'
import biryani from '../assets/biryani-hero.webp'
import paneer from '../assets/paneer-tikka-starter.webp'
import thali from '../assets/thali-hero.webp'
import { BrandIcon } from '../components/brand/Brand.jsx'
import RecentOrders from './RecentOrders.jsx'
import Suggestions from './Suggestions.jsx'

function starters(profile) {
  // Only the wording adapts to the profile; Genie applies the real rules.
  const lunch = profile?.diet === 'jain' ? 'Jain-friendly lunch in 30 minutes' : 'Vegetarian lunch in 30 minutes'
  return [
    { text: 'Something spicy under ₹300', photo: paneer },
    { text: lunch, photo: thali },
    { text: 'Find me a comforting dinner', photo: biryani },
  ]
}

function LeafIcon() {
  return (
    <svg viewBox="0 0 24 24" className="size-4 text-success" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
      <path d="M5 19c0-8 5-13 14-14-1 9-6 14-14 14Zm0 0 8-8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

/** The saved diet and allergies as chips: real profile values, never mockup defaults. */
function ProfileChips({ profile }) {
  if (!profile) return null
  const diet = DIETS.find((item) => item.value === profile.diet)
  const allergies = profile.allergens.map((value) => {
    const known = ALLERGENS.find((item) => item.value === value)
    return `No listed ${known ? known.label.split(' (')[0].toLowerCase() : value}`
  })
  const chips = [diet?.label, ...allergies].filter(Boolean)
  return (
    <ul className="mt-5 flex flex-wrap justify-center gap-2" aria-label="Your saved preferences">
      {chips.map((chip) => (
        <li key={chip} className="inline-flex items-center gap-1.5 rounded-full bg-brand-pale px-3.5 py-1.5 text-sm font-medium">
          <LeafIcon />
          {chip}
        </li>
      ))}
    </ul>
  )
}

export default function EmptyChat({ profile, onStarter, disabled = false, onReview, reviewDisabled = false }) {
  return (
    <div className="mx-auto flex w-full max-w-4xl flex-col items-center px-4 py-10 text-center sm:px-6 lg:py-14">
      <BrandIcon className="size-16 sm:size-20" />
      <h1 className="mt-5 text-[clamp(28px,4vw,48px)] font-extrabold leading-tight tracking-tight">
        What are you <span className="text-brand-strong">craving</span>?
      </h1>
      <p className="mt-2 text-lg text-muted">Tell Genie what you feel like eating.</p>
      <ProfileChips profile={profile} />
      {!profile ? (
        <p className="mt-5 text-sm text-muted">
          <Link to="/onboarding" className="font-semibold text-brand-strong underline underline-offset-4">
            Set your food preferences
          </Link>{' '}
          so Genie can respect your diet and allergies.
        </p>
      ) : null}
      <Suggestions locked={disabled} />
      <ul className="mt-8 grid w-full gap-4 sm:grid-cols-3" aria-label="Ideas to ask Genie">
        {starters(profile).map((starter) => (
          <li key={starter.text}>
            <button
              type="button"
              onClick={() => onStarter(starter.text)}
              disabled={disabled}
              className="group disabled:cursor-not-allowed disabled:opacity-60  flex h-full w-full flex-col overflow-hidden rounded-card border border-line bg-surface p-3 text-left transition-colors hover:border-brand-strong"
            >
              <span className="relative block">
                <img src={starter.photo} alt="" className="aspect-[16/9] w-full rounded-field object-cover" />
                <span className="absolute bottom-1.5 left-1.5 rounded bg-ink/70 px-1.5 py-0.5 text-[10px] font-medium text-white">
                  Illustration
                </span>
              </span>
              <span className="mt-3 flex flex-1 items-center justify-between gap-2 px-1 font-bold leading-snug">
                {starter.text}
                <svg viewBox="0 0 16 16" className="size-4 shrink-0 text-brand-strong" aria-hidden="true">
                  <path d="m6 3 5 5-5 5" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
              </span>
            </button>
          </li>
        ))}
      </ul>
      <RecentOrders locked={disabled} onReview={onReview} reviewDisabled={reviewDisabled} />
    </div>
  )
}
