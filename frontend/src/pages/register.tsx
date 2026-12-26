import { useState } from 'react'
import { signUp } from '@/api'
import { AuthField } from '@/components/auth-field'
import { AuthPanel } from '@/components/auth-panel'
import { GoogleButton } from '@/components/google-button'
import { LOGIN_HASH } from '@/utils/auth-page'
import { useAuthSubmit } from '@/utils/use-auth-submit'

const MIN_PASSWORD = 8

interface RegisterPageProps {
  onSignedIn: () => void
  /** Where "Register with Google" goes; empty hides the button. */
  googleUrl?: string
}

/** Creates an account and signs in to it. Permission to use the app is asked for afterwards. */
export function RegisterPage({ onSignedIn, googleUrl = '' }: RegisterPageProps) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [repeat, setRepeat] = useState('')
  const { error, busy, submit } = useAuthSubmit(onSignedIn)
  const mismatch = repeat !== '' && repeat !== password
  const canSubmit =
    !busy && email.trim() !== '' && password.length >= MIN_PASSWORD && repeat === password

  return (
    <AuthPanel title="Create an account">
      <form
        className="auth-form"
        noValidate
        onSubmit={(event) => {
          event.preventDefault()
          if (canSubmit) submit(() => signUp(email.trim(), password))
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
          autoComplete="new-password"
          value={password}
          onChange={setPassword}
          hint={`At least ${MIN_PASSWORD} characters.`}
        />
        <AuthField
          label="Confirm password"
          type="password"
          autoComplete="new-password"
          value={repeat}
          onChange={setRepeat}
          problem={mismatch ? 'The passwords don’t match.' : ''}
        />
        {error && (
          <div className="alert" role="alert">
            {error}
          </div>
        )}
        <button className="btn pri auth-submit" type="submit" disabled={!canSubmit}>
          {busy ? 'Please wait…' : 'Register'}
        </button>
      </form>

      {googleUrl && (
        <>
          <p className="auth-or">or</p>
          <GoogleButton href={googleUrl}>Register with Google</GoogleButton>
        </>
      )}
      <p className="auth-switch">
        Have an account? <a href={LOGIN_HASH}>Log in</a>
      </p>
    </AuthPanel>
  )
}
