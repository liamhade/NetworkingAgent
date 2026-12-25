import { createContext, useContext } from 'react'
import type { EmailResult } from '@/api'

export interface Emails {
  /** False when the server has no Apollo key: no "Get email" button. */
  available: boolean
  /** Lookups so far, by person key. */
  results: Record<string, EmailResult>
  /** Person keys being looked up. */
  pending: ReadonlySet<string>
  /** Why a person's last lookup failed. */
  errors: Record<string, string>
  lookup: (key: string) => void
}

export const EmailsContext = createContext<Emails>({
  available: false,
  results: {},
  pending: new Set(),
  errors: {},
  lookup: () => {},
})

export const useEmails = () => useContext(EmailsContext)
