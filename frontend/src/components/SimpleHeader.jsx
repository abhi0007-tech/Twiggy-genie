import { Link } from 'react-router-dom'
import { BrandLogo } from './brand/Brand.jsx'

/** Logo on the left, page actions on the right. Used outside the workspace. */
export default function SimpleHeader({ children }) {
  return (
    <header className="flex items-center justify-between gap-4 px-5 py-4 sm:px-10 sm:py-6">
      <Link to="/" aria-label="Twiggy Genie home">
        <BrandLogo className="h-8 w-auto sm:h-10" />
      </Link>
      <div className="flex items-center gap-2 sm:gap-4">{children}</div>
    </header>
  )
}
