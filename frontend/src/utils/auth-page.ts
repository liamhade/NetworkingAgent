import { useEffect, useState } from 'react'

export const LOGIN_HASH = '#/login'
export const REGISTER_HASH = '#/register'

export type AuthPage = 'login' | 'register'

/** Signed out, every address but `#/register` shows the login page. */
const pageFromHash = (): AuthPage =>
  window.location.hash === REGISTER_HASH ? 'register' : 'login'

export function useAuthPage(): AuthPage {
  const [page, setPage] = useState(pageFromHash)
  useEffect(() => {
    const onHashChange = () => setPage(pageFromHash())
    window.addEventListener('hashchange', onHashChange)
    return () => window.removeEventListener('hashchange', onHashChange)
  }, [])
  return page
}

/** Once signed in, drop `#/login` or `#/register`; any other address is where they were going. */
export function leaveAuthPage(): void {
  if ([LOGIN_HASH, REGISTER_HASH].includes(window.location.hash)) {
    window.history.replaceState(null, '', '#/')
  }
}
