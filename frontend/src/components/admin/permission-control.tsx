import type { AdminUser } from '@/api'
import { cx } from '@/utils/cx'

export type Permission = 'approved' | 'denied'

interface PermissionControlProps {
  user: AdminUser
  disabled: boolean
  onChange: (next: Permission) => void
}

/** A user's permission: a dropdown to change it, or Allow / Deny while a request is waiting. */
export function PermissionControl({ user, disabled, onChange }: PermissionControlProps) {
  if (user.is_owner) return <span className="pill con">allowed</span>
  // Usage recorded under an id without an email: there is nobody to allow.
  if (!user.email.includes('@')) return <span className="muted">—</span>

  if (user.status === 'pending') {
    return (
      <span className="perm-pending">
        <span className="muted">pending</span>
        <button
          type="button"
          className="btn xs pri"
          aria-label={`Allow ${user.email}`}
          disabled={disabled}
          onClick={() => onChange('approved')}
        >
          Allow
        </button>
        <button
          type="button"
          className="btn xs"
          aria-label={`Deny ${user.email}`}
          disabled={disabled}
          onClick={() => onChange('denied')}
        >
          Deny
        </button>
      </span>
    )
  }

  return (
    <select
      className={cx('perm', user.status ?? 'none')}
      aria-label={`Permission for ${user.email}`}
      value={user.status ?? ''}
      disabled={disabled}
      onChange={(event) => onChange(event.target.value as Permission)}
    >
      {!user.status && (
        <option value="" disabled>
          not requested
        </option>
      )}
      <option value="approved">allowed</option>
      <option value="denied">denied</option>
    </select>
  )
}
