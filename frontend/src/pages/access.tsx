import { useCallback, useEffect, useState } from 'react'
import { getAccess, requestAccess, type AccessState } from '@/api'
import { AuthPanel } from '@/components/auth-panel'

interface AccessPageProps {
  onApproved: () => void
  onSignOut: () => void
}

const TITLES = {
  none: 'Request permission',
  pending: 'Awaiting permission',
  approved: 'You’re in',
  denied: 'Permission denied',
}

interface BodyProps {
  state: AccessState
  busy: boolean
  /** They checked again and are still waiting. */
  checked: boolean
  onRequest: () => void
  onCheck: () => void
}

function Body({ state, busy, checked, onRequest, onCheck }: BodyProps) {
  if (state.status === 'denied') {
    return <p>An administrator denied your permission request.</p>
  }
  if (state.status === 'none') {
    return (
      <>
        <p>I&rsquo;m sorry, but you don&rsquo;t have permission to access Enishi yet.</p>
        <p>
          Click{' '}
          <button
            type="button"
            className="btn pri xs"
            aria-label="Click here to request permission"
            disabled={busy}
            onClick={onRequest}
          >
            here
          </button>{' '}
          to request permission.
        </p>
      </>
    )
  }
  return (
    <>
      <p>An administrator has not yet approved your permission request.</p>
      <div className="auth-acts">
        <button type="button" className="btn sm" disabled={busy} onClick={onCheck}>
          Check again
        </button>
        {!state.resend_at && (
          <button type="button" className="btn sm" disabled={busy} onClick={onRequest}>
            Send the request again
          </button>
        )}
        <span role="status">{checked && 'Not approved yet.'}</span>
      </div>
    </>
  )
}

/** What a signed-in account without permission sees instead of the app. */
export function AccessPage({ onApproved, onSignOut }: AccessPageProps) {
  const [state, setState] = useState<AccessState | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [checked, setChecked] = useState(false)

  const load = useCallback(
    async (call: () => Promise<AccessState>) => {
      setBusy(true)
      setError('')
      setChecked(false)
      try {
        const next = await call()
        if (next.status === 'approved') return onApproved()
        setState(next)
        setChecked(call === getAccess)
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
  if (!state && !problem) return null

  return (
    <AuthPanel title={state ? TITLES[state.status] : 'Something went wrong'}>
      {state && (
        <Body
          state={state}
          busy={busy}
          checked={checked}
          onRequest={() => load(requestAccess)}
          onCheck={() => load(getAccess)}
        />
      )}
      {problem && (
        <div className="alert" role="alert">
          {problem}
        </div>
      )}
      <p className="auth-switch">
        {state && <span className="auth-who">Signed in as {state.email}. </span>}
        <button type="button" className="link-btn" onClick={onSignOut}>
          Sign out
        </button>
      </p>
    </AuthPanel>
  )
}
