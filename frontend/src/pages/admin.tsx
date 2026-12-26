import { useEffect, useState } from 'react'
import {
  addToWhitelist,
  getAdminOverview,
  removeFromWhitelist,
  resetUserPassword,
  type AdminOverview,
  type AdminUser,
} from '@/api'
import { AddUserForm } from '@/components/admin/add-user-form'
import type { Permission } from '@/components/admin/permission-control'
import { TemporaryPassword } from '@/components/admin/temporary-password'
import { UsersTable } from '@/components/admin/users-table'
import { PageHeader } from '@/components/page-header'
import { ErrorBanner } from '@/pages/results'
import { withRetry } from '@/utils/retry'
import { useToast } from '@/utils/use-toast'

const setPermission = async (email: string, next: Permission): Promise<void> => {
  if (next === 'approved') await addToWhitelist(email)
  else await removeFromWhitelist(email)
}

/** The owner's page: who may use the app, and what each user's LLM calls cost. */
export function AdminPage() {
  const toast = useToast()
  const [data, setData] = useState<AdminOverview | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  /** The email whose change is in flight. */
  const [busy, setBusy] = useState<string | null>(null)
  /** The last temporary password set, shown once to pass on. */
  const [temporary, setTemporary] = useState<{ email: string; password: string } | null>(null)

  const reload = (signal?: AbortSignal) =>
    withRetry(getAdminOverview, signal)
      .then((overview) => {
        setData(overview)
        setLoadError(null)
      })
      .catch((caught: Error) => {
        if (!signal?.aborted) setLoadError(caught.message || 'Could not load users.')
      })

  useEffect(() => {
    const controller = new AbortController()
    reload(controller.signal)
    return () => controller.abort()
  }, [])

  /** Runs a change, then reloads the table. False if the change failed. */
  const run = async (target: string, action: () => Promise<unknown>): Promise<boolean> => {
    setActionError(null)
    setBusy(target)
    try {
      await action()
      await reload()
      return true
    } catch (caught) {
      setActionError((caught as Error).message)
      return false
    } finally {
      setBusy(null)
    }
  }

  const changePermission = async ({ email, status }: AdminUser, next: Permission) => {
    if (!(await run(email, () => setPermission(email, next)))) return
    // Only a choice between allowed and denied can be put back: "pending" can't be restored.
    const undo =
      status === 'approved' || status === 'denied'
        ? () => void run(email, () => setPermission(email, status))
        : undefined
    toast(`${email} is ${next === 'approved' ? 'allowed' : 'denied'}`, undo)
  }

  const resetPassword = async ({ email }: AdminUser) => {
    await run(email, async () => setTemporary(await resetUserPassword(email)))
  }

  return (
    <div className="wrap">
      <PageHeader
        title="Admin"
        subtitle="Only allowed users can open the site. Denying someone blocks them at once."
        actions={
          <AddUserForm
            onAdd={async (email) => {
              await run(email.toLowerCase(), () => addToWhitelist(email))
            }}
          />
        }
      />

      {temporary && (
        <TemporaryPassword
          key={temporary.password}
          {...temporary}
          onDismiss={() => setTemporary(null)}
        />
      )}
      {actionError && <ErrorBanner message={actionError} />}
      {loadError && <ErrorBanner message={loadError} />}

      {!data && !loadError && (
        <p className="loading">
          <span className="spin" aria-hidden="true" />
          Loading users…
        </p>
      )}
      {data && (
        <UsersTable
          data={data}
          busy={busy}
          onPermission={changePermission}
          onResetPassword={resetPassword}
        />
      )}
    </div>
  )
}
