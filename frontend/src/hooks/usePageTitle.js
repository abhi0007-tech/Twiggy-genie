import { useEffect } from 'react'
import { pageTitle } from '../workspace/mobile.js'

/** Sets the browser tab title for the screen on show. */
export default function usePageTitle(title) {
  useEffect(() => {
    document.title = pageTitle(title)
  }, [title])
}
