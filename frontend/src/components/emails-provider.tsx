import { useCallback, useEffect, useRef, useState } from 'react'
import { getEmails, lookupEmail, type EmailResult } from '@/api'
import { EmailsContext } from '@/utils/emails'

/** Holds the user's looked-up emails, so every place a person appears shows the same state. */
export function EmailsProvider({ children }: { children: React.ReactNode }) {
  const [available, setAvailable] = useState(false)
  const [results, setResults] = useState<Record<string, EmailResult>>({})
  const [pending, setPending] = useState<ReadonlySet<string>>(new Set())
  const [errors, setErrors] = useState<Record<string, string>>({})
  /** Guards against a second click before the pending state has rendered. */
  const inFlight = useRef(new Set<string>())

  useEffect(() => {
    const controller = new AbortController()
    getEmails(controller.signal)
      .then((loaded) => {
        setAvailable(loaded.available)
        setResults((current) => ({ ...loaded.results, ...current }))
      })
      // Emails are an extra: without them the pages still work.
      .catch((caught) => !controller.signal.aborted && console.error(caught))
    return () => controller.abort()
  }, [])

  const lookup = useCallback((key: string) => {
    if (inFlight.current.has(key)) return
    inFlight.current.add(key)
    setPending(new Set(inFlight.current))
    setErrors((current) => ({ ...current, [key]: '' }))
    lookupEmail(key)
      .then((result) => setResults((current) => ({ ...current, [key]: result })))
      .catch((caught: Error) => setErrors((current) => ({ ...current, [key]: caught.message })))
      .finally(() => {
        inFlight.current.delete(key)
        setPending(new Set(inFlight.current))
      })
  }, [])

  return (
    <EmailsContext.Provider value={{ available, results, pending, errors, lookup }}>
      {children}
    </EmailsContext.Provider>
  )
}
