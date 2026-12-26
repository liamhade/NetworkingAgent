import { useState } from 'react'
import { Icon } from '@/components/icon'

/** Allow an email before its owner has asked, or even has an account. */
export function AddUserForm({ onAdd }: { onAdd: (email: string) => Promise<void> }) {
  const [email, setEmail] = useState('')
  const [adding, setAdding] = useState(false)

  const add = async (event: React.FormEvent) => {
    event.preventDefault()
    const value = email.trim()
    if (!value) return
    setAdding(true)
    await onAdd(value)
    setAdding(false)
    setEmail('')
  }

  return (
    <form className="admin-add-row" onSubmit={add}>
      <input
        type="email"
        required
        aria-label="Allow an email in advance"
        placeholder="Allow an email in advance"
        autoComplete="off"
        value={email}
        onChange={(event) => setEmail(event.target.value)}
      />
      <button type="submit" className="btn" disabled={adding || !email.trim()}>
        <Icon name="plus" />
        Allow
      </button>
    </form>
  )
}
