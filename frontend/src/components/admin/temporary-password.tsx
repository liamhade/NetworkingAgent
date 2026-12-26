import { useState } from 'react'
import { Icon } from '@/components/icon'

interface TemporaryPasswordProps {
  email: string
  password: string
  onDismiss: () => void
}

/** The password just set for a user, shown once for the owner to pass on. */
export function TemporaryPassword({ email, password, onDismiss }: TemporaryPasswordProps) {
  const [copied, setCopied] = useState(false)
  return (
    <div className="card admin-temp" role="status">
      <Icon name="check" />
      <div>
        <p>
          New temporary password for <b>{email}</b>. Send it to them; it isn&rsquo;t shown again.
          They can change it from the top bar after signing in.
        </p>
        <div className="admin-temp-row">
          <code>{password}</code>
          <button
            type="button"
            className="btn xs"
            onClick={() =>
              navigator.clipboard
                ?.writeText(password)
                .then(() => setCopied(true))
                .catch(() => {})
            }
          >
            <Icon name="copy" />
            {copied ? 'Copied' : 'Copy'}
          </button>
          <button
            type="button"
            className="btn xs ghost"
            aria-label="Dismiss"
            onClick={onDismiss}
          >
            <Icon name="x" />
          </button>
        </div>
      </div>
    </div>
  )
}
