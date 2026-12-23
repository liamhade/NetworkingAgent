import { useCallback, useEffect, useRef, useState } from 'react'
import {
  createDigest,
  deleteDigest,
  listDigests,
  runDigest,
  updateDigest,
  type Digest,
  type DigestList,
  type SearchConfig,
} from '@/api'
import { DigestForm } from '@/components/digest-form'
import { Icon } from '@/components/icon'
import { PageHeader } from '@/components/page-header'
import { ErrorBanner } from '@/pages/results'
import { describeSchedule } from '@/utils/digest-schedule'
import { formatRelativeDate } from '@/utils/format-date'
import { withRetry } from '@/utils/retry'
import { viewHash } from '@/utils/view'

/** How often to re-list while a digest is searching. */
const POLL_MS = 5000

const nextFormat = new Intl.DateTimeFormat(undefined, {
  weekday: 'short',
  month: 'short',
  day: 'numeric',
  hour: 'numeric',
  minute: '2-digit',
})

const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`

function lastRunText(last: NonNullable<Digest['last_run']>): string {
  const when = formatRelativeDate(new Date(last.at))
  if (last.status === 'sent') {
    const found = [
      last.jobs && count(last.jobs, 'job', 'jobs'),
      last.people && count(last.people, 'person', 'people'),
    ].filter(Boolean)
    return `Last email: ${when}, ${found.join(' and ')}`
  }
  if (last.status === 'nothing_new') return `Last run: ${when}. Nothing new, so no email was sent`
  return `Last run: ${when}. ${last.detail}`
}

interface DigestsPageProps {
  /** Saved searches a digest can run. */
  configs: SearchConfig[]
  configsLoading: boolean
  /** Open the form for this saved search ("Email me this search"); consumed on arrival. */
  scheduleFor: string | null
  onScheduleForHandled: () => void
  /** A digest's search started or ended: Previous Searches and the entity lists changed. */
  onSearchesChanged: () => void
}

/** Scheduled emails: saved searches that run on an interval and email what is new. */
export function DigestsPage({
  configs,
  configsLoading,
  scheduleFor,
  onScheduleForHandled,
  onSearchesChanged,
}: DigestsPageProps) {
  const [data, setData] = useState<DigestList | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  /** The digest being edited, or a new one (for one saved search, when asked for). */
  const [editing, setEditing] = useState<string | null>(null)
  const [adding, setAdding] = useState<{ configId?: string } | null>(
    scheduleFor ? { configId: scheduleFor } : null,
  )
  const [confirming, setConfirming] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)

  useEffect(() => {
    if (scheduleFor) onScheduleForHandled()
  }, [scheduleFor, onScheduleForHandled])

  const reload = useCallback(
    (signal?: AbortSignal) =>
      withRetry(listDigests, signal)
        .then((loaded) => {
          setData(loaded)
          setLoadError(null)
        })
        .catch((caught: Error) => {
          if (!signal?.aborted) setLoadError(caught.message || 'Could not load your digests.')
        }),
    [],
  )
  useEffect(() => {
    const controller = new AbortController()
    reload(controller.signal)
    return () => controller.abort()
  }, [reload])

  const digests = data?.digests ?? []
  const running = digests.some((digest) => digest.running)
  const wasRunning = useRef(false)
  useEffect(() => {
    if (wasRunning.current && !running) onSearchesChanged()
    wasRunning.current = running
    if (!running) return
    const timer = window.setInterval(() => {
      reload()
      onSearchesChanged()
    }, POLL_MS)
    return () => window.clearInterval(timer)
  }, [running, reload, onSearchesChanged])

  const act = async (id: string, action: () => Promise<unknown>) => {
    setBusy(id)
    setActionError(null)
    try {
      await action()
      await reload()
    } catch (caught) {
      setActionError((caught as Error).message)
    } finally {
      setBusy(null)
      setConfirming(null)
    }
  }

  const available = data?.available ?? false
  const canAdd = available && configs.length > 0

  return (
    <div className="wrap narrow">
      <PageHeader
        title="Email digests"
        subtitle={
          data?.email
            ? `New jobs and people to connect with, sent to ${data.email} when you choose.`
            : 'New jobs and people to connect with, emailed when you choose.'
        }
        actions={
          canAdd &&
          !adding &&
          digests.length > 0 && (
            <button type="button" className="btn pri" onClick={() => setAdding({})}>
              <Icon name="plus" />
              New digest
            </button>
          )
        }
      />
      {loadError && <ErrorBanner message={loadError} />}
      {actionError && <ErrorBanner message={actionError} />}
      {data && !available && (
        <p className="alert" role="status">
          <Icon name="alert" size="sm" />
          {data.reason}
        </p>
      )}
      {!data && !loadError && (
        <p className="loading">
          <span className="spin" aria-hidden="true" />
          Loading digests…
        </p>
      )}

      {adding && canAdd && (
        <section className="card digest" aria-label="New digest">
          <DigestForm
            configs={configs}
            key={adding.configId ?? 'new'}
            defaultConfigId={adding.configId}
            minHours={data!.min_hours}
            submitLabel="Start digest"
            onCancel={() => setAdding(null)}
            onSubmit={async (configId, schedule) => {
              await createDigest(configId, schedule)
              setAdding(null)
              await reload()
            }}
          />
        </section>
      )}

      {data && !adding && digests.length === 0 && available && (
        <div className="card lib-empty">
          <Icon name="mail" size="lg" />
          {configs.length > 0 ? (
            <>
              <p>
                Pick a saved search and how often to run it. Each email only has jobs and people
                you haven&rsquo;t been sent before.
              </p>
              <button type="button" className="btn pri" onClick={() => setAdding({})}>
                Set up a digest
              </button>
            </>
          ) : (
            !configsLoading && (
              <>
                <p>
                  A digest runs one of your saved searches. Fill in the search form and choose
                  &ldquo;Save current setup&rdquo; first.
                </p>
                <a className="btn pri" href={viewHash('search')}>
                  Go to search
                </a>
              </>
            )
          )}
        </div>
      )}

      <ul className="digests">
        {digests.map((digest) => {
          const name = digest.config_name ?? 'Deleted saved search'
          const disabled = busy === digest.id
          if (editing === digest.id) {
            return (
              <li key={digest.id} className="card digest">
                <DigestForm
                  configs={configs}
                  initial={{ configId: digest.config_id, schedule: digest.schedule }}
                  minHours={data!.min_hours}
                  submitLabel="Save changes"
                  onCancel={() => setEditing(null)}
                  onSubmit={async (configId, schedule) => {
                    await updateDigest(digest.id, { config_id: configId, schedule })
                    setEditing(null)
                    await reload()
                  }}
                />
              </li>
            )
          }
          const failed = digest.last_run?.status === 'failed'
          return (
            <li key={digest.id} className="card digest">
              <h2>
                {name}
                {digest.running ? (
                  <span className="pill con tight">Running</span>
                ) : (
                  !digest.enabled && <span className="pill neu tight">Paused</span>
                )}
              </h2>
              <p>{describeSchedule(digest.schedule)}</p>
              <p className="muted">
                {digest.running
                  ? 'Searching now. The email goes out when it finishes.'
                  : digest.enabled && `Next: ${nextFormat.format(new Date(digest.next_run_at))}`}
              </p>
              {digest.last_run && !digest.running && (
                <p className={failed ? 'hint err' : 'muted'}>{lastRunText(digest.last_run)}</p>
              )}
              {confirming === digest.id ? (
                <div className="digest-acts">
                  <span>Delete this digest?</span>
                  <button type="button" className="btn sm" onClick={() => setConfirming(null)}>
                    Keep
                  </button>
                  <button
                    type="button"
                    className="btn sm danger"
                    aria-label={`Confirm delete ${name}`}
                    disabled={disabled}
                    onClick={() => act(digest.id, () => deleteDigest(digest.id))}
                  >
                    Delete
                  </button>
                </div>
              ) : (
                <div className="digest-acts">
                  <button
                    type="button"
                    className="btn sm"
                    aria-label={`Send ${name} now`}
                    disabled={disabled || digest.running || !available || !digest.config_name}
                    onClick={() => act(digest.id, () => runDigest(digest.id))}
                  >
                    <Icon name="send" size="sm" />
                    Send now
                  </button>
                  <button
                    type="button"
                    className="btn sm"
                    aria-label={`${digest.enabled ? 'Pause' : 'Resume'} ${name}`}
                    disabled={
                      disabled || (!digest.enabled && (!available || !digest.config_name))
                    }
                    onClick={() =>
                      act(digest.id, () => updateDigest(digest.id, { enabled: !digest.enabled }))
                    }
                  >
                    {digest.enabled ? 'Pause' : 'Resume'}
                  </button>
                  <button
                    type="button"
                    className="btn sm ghost"
                    aria-label={`Edit ${name}`}
                    disabled={disabled || configs.length === 0}
                    onClick={() => setEditing(digest.id)}
                  >
                    Edit
                  </button>
                  <button
                    type="button"
                    className="btn sm ghost"
                    aria-label={`Delete ${name}`}
                    disabled={disabled}
                    onClick={() => setConfirming(digest.id)}
                  >
                    Delete
                  </button>
                </div>
              )}
            </li>
          )
        })}
      </ul>
    </div>
  )
}
