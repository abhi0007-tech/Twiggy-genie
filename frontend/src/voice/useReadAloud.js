import { useEffect, useState } from 'react'
import { canReadAloud, createReader, stopSpeaking } from './speech.js'

const browser = typeof window === 'undefined' ? null : window

/**
 * Read one Genie message aloud on request; never on its own. `readingId` is the
 * message being read, or null. Reading stops when the thread goes away.
 */
export default function useReadAloud() {
  const [readingId, setReadingId] = useState(null)
  const [reader] = useState(() => createReader(browser, setReadingId))

  useEffect(() => () => stopSpeaking(browser), [])

  return { supported: canReadAloud(browser), readingId, read: reader.read, stop: reader.stop }
}
