import { useCallback, useEffect, useState } from 'react'
import { getAuthConfig, isNoAccess, NO_ACCESS_EVENT, signOut, UNAUTHORIZED_EVENT } from '@/api'
import { AuthPanel } from '@/components/auth-panel'
import { AccessPage } from '@/pages/access'
import { LoginPage } from '@/pages/login'
import { RegisterPage } from '@/pages/register'
import { AuthContext } from '@/utils/auth-context'
import { leaveAuthPage, useAuthPage } from '@/utils/auth-page'

type Phase = 'checking' | 'signed-in' | 'signed-out' | 'no-access' | 'offline'

async function currentPhase(signal?: AbortSignal): Promise<Phase> {
  const response = await fetch('/api/me', { signal })
  if (response.ok) return 'signed-in'
  if (response.status === 401) return 'signed-out'
  return (await isNoAccess(response)) ? 'no-access' : 'offline'
}

/**
 * Shows the app only to a signed-in, approved user. Asks `/api/auth/config` and `/api/me`, then
 * goes back to the login page whenever any API call answers 401, or to the permission page when
 * the account isn't approved. Children remount on every sign-in, so one user's data never
 * lingers for the next.
 */
export function AuthGate({ children }: { children: React.ReactNode }) {
  const [phase, setPhase] = useState<Phase>('checking')
  const [enabled, setEnabled] = useState(false)
  const [localDev, setLocalDev] = useState(false)
  const [googleUrl, setGoogleUrl] = useState('')
  const [session, setSession] = useState(0)
  const authPage = useAuthPage()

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
    if (next === 'signed-in' || next === 'no-access') leaveAuthPage()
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
      <AuthPanel title="Can’t reach the server">
        <p>Check your connection and reload the page.</p>
      </AuthPanel>
    )
  }
  if (phase === 'signed-out') {
    // Local dev mode has no accounts to create.
    if (authPage === 'register' && !localDev) {
      return <RegisterPage googleUrl={googleUrl} onSignedIn={enter} />
    }
    return <LoginPage localDev={localDev} googleUrl={googleUrl} onSignedIn={enter} />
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
