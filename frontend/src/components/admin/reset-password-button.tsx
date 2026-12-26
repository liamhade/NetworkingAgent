import { useState } from 'react'

interface ResetPasswordButtonProps {
  email: string
  disabled: boolean
  onReset: () => Promise<void>
}

/** Sets a new temporary password after a second click: the old one stops working. */
export function ResetPasswordButton({ email, disabled, onReset }: ResetPasswordButtonProps) {
  const [confirming, setConfirming] = useState(false)
  if (!confirming) {
    return (
      <button
        type="button"
        className="btn xs ghost"
        aria-label={`Reset password for ${email}`}
        title="Set a new temporary password to send them"
        disabled={disabled}
        onClick={() => setConfirming(true)}
      >
        Reset password
      </button>
    )
  }
  return (
    <>
      <button
        type="button"
        className="btn xs danger"
        disabled={disabled}
        onClick={() => onReset().finally(() => setConfirming(false))}
      >
        Confirm reset
      </button>
      <button
        type="button"
        className="btn xs ghost"
        disabled={disabled}
        onClick={() => setConfirming(false)}
      >
        Cancel
      </button>
    </>
  )
}
