import { useCallback, useEffect, useState } from 'react'
import { getAccess, requestAccess, type AccessState } from '@/api'
import { BrandMark } from '@/components/brand-mark'
import { fullDateFormat } from '@/utils/format-date'

interface AccessPageProps {
  onApproved: () => void
  onSignOut: () => void
}

const HEADINGS = {
  none: 'Request access',
  pending: 'Waiting for approval',
  approved: 'You’re in',
  denied: 'Access declined',
}

function Explanation({ state }: { state: AccessState }) {
  const who = <strong>{state.email}</strong>
  if (state.status === 'denied') {
    return <p className="hint">The owner declined access for {who}.</p>
  }
  if (state.status === 'none') {
    return (
      <p className="hint">
        You&rsquo;re signed in as {who}, which isn&rsquo;t on the guest list yet. Requesting access
        emails the owner.
      </p>
    )
  }
  return (
    <p className="hint">
      {state.emailed
        ? 'We emailed the owner about '
        : 'Your request is on the owner’s list, but no email has reached them for '}
      {who}.
      {state.resend_at &&
        ` You can send another after ${fullDateFormat.format(new Date(state.resend_at))}.`}
    </p>
  )
}

/** What a signed-in account that isn't approved sees instead of the app. */
export function AccessPage({ onApproved, onSignOut }: AccessPageProps) {
  const [state, setState] = useState<AccessState | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [checked, setChecked] = useState(false)

  const load = useCallback(
    async (call: () => Promise<AccessState>) => {
      setBusy(true)
      setError('')
      try {
        const next = await call()
        if (next.status === 'approved') return onApproved()
        setState(next)
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Something went wrong. Please try again.')
      } finally {
        setBusy(false)
      }
    },
    [onApproved],
  )

  useEffect(() => {
    getAccess()
      .then((next) => (next.status === 'approved' ? onApproved() : setState(next)))
      .catch((err: Error) => setError(err.message))
  }, [onApproved])

  const problem = error || state?.problem
  const canSend = state?.status === 'none' || (state?.status === 'pending' && !state.resend_at)

  return (
    <main className="auth-page">
      <div className="card auth-card">
        <p className="auth-brand auth-mark">
          <BrandMark size={32} />
          enishi
        </p>
        {state && (
          <>
            <h1>{HEADINGS[state.status]}</h1>
            <Explanation state={state} />
          </>
        )}
        {problem && (
          <div className="alert" role="alert">
            {problem}
          </div>
        )}
        {canSend && (
          <button
            type="button"
            className="btn pri auth-submit"
            disabled={busy}
            onClick={() => {
              setChecked(false)
              load(requestAccess)
            }}
          >
            {state.status === 'none' ? 'Request access' : 'Email the owner again'}
          </button>
        )}
        {state?.status === 'pending' && (
          <button
            type="button"
            className="btn auth-submit"
            disabled={busy}
            onClick={async () => {
              await load(getAccess)
              setChecked(true)
            }}
          >
            Check again
          </button>
        )}
        <p className="auth-switch" role="status">
          {checked && state?.status === 'pending' && 'Not approved yet. '}
          <button type="button" className="link-btn" onClick={onSignOut}>
            Sign out
          </button>
        </p>
      </div>
    </main>
  )
}
