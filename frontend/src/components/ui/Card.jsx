/** Off-white card with the warm border. `as` picks the element (section, article, div). */
export default function Card({ as: Element = 'div', className = '', children, ...props }) {
  return (
    <Element className={`rounded-card border border-line bg-surface ${className}`} {...props}>
      {children}
    </Element>
  )
}
