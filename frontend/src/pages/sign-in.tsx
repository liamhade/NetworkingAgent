import { useId, useState } from 'react'
import { signIn, signUp } from '@/api'
import { BrandMark } from '@/components/brand-mark'

type Mode = 'sign-in' | 'sign-up'

const MIN_PASSWORD = 8

interface SignInPageProps {
  onSignedIn: () => void
  /** `LOCAL_DEV_MODE`: any email and password (even empty) sign in as TEST_USER. */
  localDev?: boolean
}

/** Email + password sign-in and account creation. Access is asked for afterwards. */
export function SignInPage({ onSignedIn, localDev = false }: SignInPageProps) {
  const [mode, setMode] = useState<Mode>('sign-in')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const ids = { email: useId(), password: useId(), hint: useId() }

  const creating = mode === 'sign-up'
  const canSubmit =
    !busy &&
    (localDev ||
      (email.trim() !== '' &&
        password !== '' &&
        (!creating || password.length >= MIN_PASSWORD)))

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    if (!canSubmit) return
    setBusy(true)
    setError('')
    try {
      await (creating ? signUp : signIn)(email.trim(), password)
      onSignedIn()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Something went wrong. Please try again.')
    } finally {
      setBusy(false)
    }
  }

  function switchTo(next: Mode) {
    setMode(next)
    setError('')
    setPassword('')
  }

  return (
    <main className="auth-page">
      <form className="card auth-card" onSubmit={submit} noValidate>
        <h1 className="auth-brand">
          <BrandMark size={40} />
          enishi
        </h1>
        <p className="hint">
          {creating
            ? 'Create an account, then request access.'
            : 'Sign in to find companies, jobs and people to connect with.'}
        </p>
        {localDev && (
          <p className="dev-note" role="note">
            <b>Local dev mode.</b> Any email and password (or none) sign you in as TEST_USER.
          </p>
        )}

        <div className="field">
          <label htmlFor={ids.email}>Email</label>
          <input
            id={ids.email}
            type="email"
            autoComplete="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            required
          />
        </div>
        <div className="field">
          <label htmlFor={ids.password}>Password</label>
          <input
            id={ids.password}
            type="password"
            autoComplete={creating ? 'new-password' : 'current-password'}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            aria-describedby={creating ? ids.hint : undefined}
            required
          />
          {creating && (
            <div className="hint" id={ids.hint}>
              At least {MIN_PASSWORD} characters.
            </div>
          )}
        </div>

        {error && (
          <div className="alert" role="alert">
            {error}
          </div>
        )}

        <button className="btn pri auth-submit" type="submit" disabled={!canSubmit}>
          {busy ? 'Please wait…' : creating ? 'Create account' : 'Sign in'}
        </button>

        {!localDev && (
          <p className="auth-switch">
            {creating ? 'Have an account?' : 'New here?'}{' '}
            <button
              type="button"
              className="link-btn"
              onClick={() => switchTo(creating ? 'sign-in' : 'sign-up')}
            >
              {creating ? 'Sign in' : 'Create an account'}
            </button>
          </p>
        )}
      </form>
    </main>
  )
}
