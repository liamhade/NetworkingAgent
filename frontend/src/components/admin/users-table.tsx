import type { AdminOverview, AdminUsage, AdminUser } from '@/api'
import { PermissionControl, type Permission } from '@/components/admin/permission-control'
import { ResetPasswordButton } from '@/components/admin/reset-password-button'
import { formatRelativeDate, fullDateFormat } from '@/utils/format-date'
import { usd } from '@/utils/format-usd'

const count = new Intl.NumberFormat()
const compact = new Intl.NumberFormat(undefined, { notation: 'compact', maximumFractionDigits: 1 })

function When({ iso }: { iso: string | null }) {
  if (!iso) return <span className="muted">—</span>
  const date = new Date(iso)
  return (
    <time dateTime={iso} title={fullDateFormat.format(date)}>
      {formatRelativeDate(date)}
    </time>
  )
}

function Usage({ usage }: { usage: AdminUsage }) {
  return (
    <>
      {usd.format(usage.cost_usd)}
      <span className="usage-detail" title={`${count.format(usage.total_tokens)} tokens`}>
        {count.format(usage.calls)} calls · {compact.format(usage.total_tokens)} tokens
      </span>
    </>
  )
}

function UserCell({ user }: { user: AdminUser }) {
  return (
    <span className="admin-email">
      {user.email}
      {user.is_owner && <span className="pill neu tight">you</span>}
      {user.status === 'pending' && !user.google_verified && (
        <span
          className="pill bad tight"
          title="Signed up with a password: anyone could have typed this address"
        >
          Unverified email
        </span>
      )}
    </span>
  )
}

interface UsersTableProps {
  data: AdminOverview
  /** The email whose change is in flight. */
  busy: string | null
  onPermission: (user: AdminUser, next: Permission) => void
  onResetPassword: (user: AdminUser) => Promise<void>
}

export function UsersTable({ data, busy, onPermission, onResetPassword }: UsersTableProps) {
  return (
    <div className="card admin-table-wrap">
      <table className="admin-table">
        <caption className="sr">Users, their permission and LLM usage</caption>
        <thead>
          <tr>
            <th scope="col">User</th>
            <th scope="col">Requested</th>
            <th scope="col">Last used</th>
            <th scope="col">Permission</th>
            <th scope="col" className="r">
              Usage
            </th>
            <th scope="col">
              <span className="sr">Password</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {data.users.length === 0 && (
            <tr>
              <td colSpan={6} className="muted">
                No users yet.
              </td>
            </tr>
          )}
          {data.users.map((user) => (
            <tr key={user.email} aria-busy={busy === user.email || undefined}>
              <th scope="row">
                <UserCell user={user} />
              </th>
              <td>
                <When iso={user.requested_at} />
              </td>
              <td>
                <When iso={user.usage.last_used_at || null} />
              </td>
              <td>
                <PermissionControl
                  user={user}
                  disabled={busy !== null}
                  onChange={(next) => onPermission(user, next)}
                />
              </td>
              <td className="r num">
                <Usage usage={user.usage} />
              </td>
              <td>
                <div className="admin-acts">
                  {user.status === 'approved' && !user.is_owner && user.email.includes('@') && (
                    <ResetPasswordButton
                      email={user.email}
                      disabled={busy !== null}
                      onReset={() => onResetPassword(user)}
                    />
                  )}
                </div>
              </td>
            </tr>
          ))}
        </tbody>
        {data.users.length > 0 && (
          <tfoot>
            <tr>
              <th scope="row">Total</th>
              <td colSpan={3} />
              <td className="r num">
                <Usage usage={data.totals} />
              </td>
              <td />
            </tr>
          </tfoot>
        )}
      </table>
    </div>
  )
}
