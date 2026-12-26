import { useEffect, useState } from 'react'
import { signIn } from '@/api'
import { AuthField } from '@/components/auth-field'
import { AuthPanel } from '@/components/auth-panel'
import { GoogleButton } from '@/components/google-button'
import { REGISTER_HASH } from '@/utils/auth-page'
import { useAuthSubmit } from '@/utils/use-auth-submit'

/** The `?signin_error=` codes `/api/auth/google/callback` returns with. */
const GOOGLE_ERRORS: Record<string, string> = {
  cancelled: 'Google sign-in was cancelled.',
  expired: 'That Google sign-in expired. Please try again.',
  unverified: 'Google hasn’t verified that email address, so it can’t be used to sign in.',
  failed: 'Google sign-in didn’t work. Please try again.',
}

function googleError(): string {
  const code = new URLSearchParams(window.location.search).get('signin_error')
  return code ? (GOOGLE_ERRORS[code] ?? GOOGLE_ERRORS.failed) : ''
}

interface LoginPageProps {
  onSignedIn: () => void
  /** `LOCAL_DEV_MODE`: any email and password (even empty) sign in as TEST_USER. */
  localDev?: boolean
  /** Where "Sign in with Google" goes; empty hides the button. */
  googleUrl?: string
}

export function LoginPage({ onSignedIn, localDev = false, googleUrl = '' }: LoginPageProps) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const { error, busy, submit } = useAuthSubmit(onSignedIn, googleError)
  const canSubmit = !busy && (localDev || (email.trim() !== '' && password !== ''))

  // Shown once: a reload shouldn't repeat it.
  useEffect(() => {
    const url = new URL(window.location.href)
    if (!url.searchParams.has('signin_error')) return
    url.searchParams.delete('signin_error')
    window.history.replaceState(null, '', url)
  }, [])

  return (
    <AuthPanel title="Log in to enishi">
      {localDev && (
        <p className="dev-note" role="note">
          <b>Local dev mode.</b> Any email and password (or none) sign you in as TEST_USER.
        </p>
      )}
      <form
        className="auth-form"
        noValidate
        onSubmit={(event) => {
          event.preventDefault()
          if (canSubmit) submit(() => signIn(email.trim(), password))
        }}
      >
        <AuthField
          label="Email"
          type="email"
          autoComplete="email"
          value={email}
          onChange={setEmail}
        />
        <AuthField
          label="Password"
          type="password"
          autoComplete="current-password"
          value={password}
          onChange={setPassword}
        />
        {error && (
          <div className="alert" role="alert">
            {error}
          </div>
        )}
        <button className="btn pri auth-submit" type="submit" disabled={!canSubmit}>
          {busy ? 'Please wait…' : 'Log in'}
        </button>
      </form>

      {!localDev && googleUrl && (
        <>
          <p className="auth-or">or</p>
          <GoogleButton href={googleUrl}>Sign in with Google</GoogleButton>
        </>
      )}
      {!localDev && (
        <p className="auth-switch">
          New here? <a href={REGISTER_HASH}>Create an account</a>
        </p>
      )}
    </AuthPanel>
  )
}
