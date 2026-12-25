import { useCallback, useEffect, useState } from 'react'
import { getAuthConfig, isNoAccess, NO_ACCESS_EVENT, signOut, UNAUTHORIZED_EVENT } from '@/api'
import { AccessPage } from '@/pages/access'
import { SignInPage } from '@/pages/sign-in'
import { AuthContext } from '@/utils/auth-context'

type Phase = 'checking' | 'signed-in' | 'signed-out' | 'no-access' | 'offline'

async function currentPhase(signal?: AbortSignal): Promise<Phase> {
  const response = await fetch('/api/me', { signal })
  if (response.ok) return 'signed-in'
  if (response.status === 401) return 'signed-out'
  return (await isNoAccess(response)) ? 'no-access' : 'offline'
}

/**
 * Shows the app only to a signed-in, approved user. Asks `/api/auth/config` and `/api/me`, then
 * goes back to the sign-in page whenever any API call answers 401, or to the access page when
 * the account isn't approved. Children remount on every sign-in, so one user's data never
 * lingers for the next.
 */
export function AuthGate({ children }: { children: React.ReactNode }) {
  const [phase, setPhase] = useState<Phase>('checking')
  const [enabled, setEnabled] = useState(false)
  const [localDev, setLocalDev] = useState(false)
  const [googleUrl, setGoogleUrl] = useState('')
  const [session, setSession] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    getAuthConfig(controller.signal)
      .then(async (config) => {
        setEnabled(config.enabled)
        setLocalDev(config.local_dev ?? false)
        setGoogleUrl(config.google_url ?? '')
        if (!config.enabled) return setPhase('signed-in')
        setPhase(await currentPhase(controller.signal))
      })
      .catch(() => !controller.signal.aborted && setPhase('offline'))
    return () => controller.abort()
  }, [])

  useEffect(() => {
    const onUnauthorized = () =>
      setPhase((p) => (p === 'signed-in' || p === 'no-access' ? 'signed-out' : p))
    const onNoAccess = () => setPhase((p) => (p === 'signed-in' ? 'no-access' : p))
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauthorized)
    window.addEventListener(NO_ACCESS_EVENT, onNoAccess)
    return () => {
      window.removeEventListener(UNAUTHORIZED_EVENT, onUnauthorized)
      window.removeEventListener(NO_ACCESS_EVENT, onNoAccess)
    }
  }, [])

  /** After signing in, or being approved: see what this account may open. */
  const enter = useCallback(async () => {
    const next = await currentPhase().catch((): Phase => 'offline')
    setSession((n) => n + 1)
    setPhase(next)
  }, [])

  const handleSignOut = useCallback(async () => {
    try {
      await signOut()
    } finally {
      setPhase('signed-out')
    }
  }, [])

  if (phase === 'checking') return null
  if (phase === 'offline') {
    return (
      <main className="auth-page">
        <div className="card auth-card">
          <h1>Can&rsquo;t reach the server</h1>
          <p className="hint">Check your connection and reload the page.</p>
        </div>
      </main>
    )
  }
  if (phase === 'signed-out') {
    return <SignInPage localDev={localDev} googleUrl={googleUrl} onSignedIn={enter} />
  }
  if (phase === 'no-access') return <AccessPage onApproved={enter} onSignOut={handleSignOut} />
  return (
    <AuthContext.Provider value={{ enabled, localDev, signOut: handleSignOut }}>
      <div key={session} style={{ display: 'contents' }}>
        {children}
      </div>
    </AuthContext.Provider>
  )
}
