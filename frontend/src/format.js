// Display helpers. Amounts arrive from the server as decimal strings ("249.50").

const whole = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 })
const exact = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', minimumFractionDigits: 2 })

/** "249.50" -> "₹249.50", "300.00" -> "₹300" */
export function rupees(value) {
  const amount = Number(value ?? 0)
  if (!Number.isFinite(amount)) return '—'
  return Number.isInteger(amount) ? whole.format(amount) : exact.format(amount)
}

/** 27.4 -> "27 min" */
export function minutes(value) {
  const amount = Number(value)
  if (!Number.isFinite(amount)) return '—'
  return `${Math.max(1, Math.round(amount))} min`
}
