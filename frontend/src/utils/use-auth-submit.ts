import { useState } from 'react'

/** Runs a login or register call: busy while it runs, then `onDone`, or the error to show. */
export function useAuthSubmit(onDone: () => void, initialError: string | (() => string) = '') {
  const [error, setError] = useState(initialError)
  const [busy, setBusy] = useState(false)

  async function submit(call: () => Promise<void>) {
    setBusy(true)
    setError('')
    try {
      await call()
      onDone()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Something went wrong. Please try again.')
    } finally {
      setBusy(false)
    }
  }

  return { error, busy, submit }
}
