import { Icon } from '@/components/icon'
import { useEmails } from '@/utils/emails'
import { useToast } from '@/utils/use-toast'

/**
 * A person's work email: the "Get email" button (each lookup can spend an Apollo credit, so it
 * is never automatic), then the address with Copy and mailto, or why there is none.
 */
export function PersonEmail({ personKey, name }: { personKey: string; name: string }) {
  const { available, results, pending, errors, lookup } = useEmails()
  const toast = useToast()
  const result = results[personKey]
  if (!personKey || (!result && !available)) return null

  if (result?.status === 'not_found') {
    return <div className="pemail none">No work email found for {name}.</div>
  }

  if (result) {
    const copy = async () => {
      try {
        await navigator.clipboard.writeText(result.email)
        toast('Email copied to clipboard')
      } catch {
        toast('Could not copy. Select the address and copy it instead.')
      }
    }
    return (
      <div className="pemail">
        <Icon name="mail" size="sm" />
        <a href={`mailto:${result.email}`}>{result.email}</a>
        {result.email_status && result.email_status !== 'verified' && (
          <span className="pill neu tight" title="Apollo's status for this address">
            {result.email_status}
          </span>
        )}
        <button type="button" className="btn xs" onClick={copy} aria-label={`Copy ${name}'s email`}>
          <Icon name="copy" size="sm" />
          Copy
        </button>
      </div>
    )
  }

  const loading = pending.has(personKey)
  return (
    <div className="pemail">
      <button
        type="button"
        className="btn xs"
        onClick={() => lookup(personKey)}
        disabled={loading}
        aria-label={`Get ${name}'s email`}
        title="Looks up their work email with Apollo (may use a credit)"
      >
        <Icon name="mail" size="sm" />
        {loading ? 'Looking up…' : 'Get email'}
      </button>
      {errors[personKey] && (
        <span className="err" role="alert">
          {errors[personKey]}
        </span>
      )}
    </div>
  )
}
