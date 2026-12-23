import { Component } from 'react'
import { BrandIcon } from './brand/Brand.jsx'
import Button from './ui/Button.jsx'

/** Last-resort screen: a plain message instead of a blank page or a stack trace. */
export default class ErrorBoundary extends Component {
  state = { failed: false }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  render() {
    if (!this.state.failed) return this.props.children
    return (
      <main className="flex min-h-dvh flex-col items-center justify-center gap-4 px-6 text-center">
        <BrandIcon className="size-16" />
        <h1 className="text-2xl font-bold">Something went wrong</h1>
        <p className="max-w-sm text-muted">The page hit an unexpected problem. Reloading usually fixes it.</p>
        <Button onClick={() => window.location.reload()}>Reload</Button>
      </main>
    )
  }
}
