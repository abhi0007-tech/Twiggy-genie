import icon from '../../assets/icon-512.png'
import logo from '../../assets/logo.png'

/** Horizontal logo. The wordmark is dark brown: use it only on light backgrounds. */
export function BrandLogo({ className = 'h-9 w-auto' }) {
  return <img src={logo} alt="Twiggy Genie" className={className} width="543" height="128" decoding="async" />
}

/** The standalone pin-and-bowl icon. Decorative unless `label` is given. */
export function BrandIcon({ className = 'size-8', label }) {
  return <img src={icon} alt={label ?? ''} className={className} width="512" height="512" decoding="async" />
}
