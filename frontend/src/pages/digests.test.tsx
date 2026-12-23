import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Digest, DigestList } from '@/api'
import App from '@/App'

/** The Digests page, rendered through `App` with `fetch` stubbed. */

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

const CONFIGS = [
  { id: 'c1', name: 'NYC data', params: { background: 'b', location: '', looking_for: 'l' } },
  { id: 'c2', name: 'Biotech', params: { background: 'b', location: '', looking_for: 'l' } },
].map((config) => ({ ...config, created_at: '', updated_at: '' }))

const digest = (changes: Partial<Digest> = {}): Digest => ({
  id: 'd1',
  config_id: 'c1',
  config_name: 'NYC data',
  schedule: {
    every: 1,
    unit: 'day',
    weekdays: [0],
    day_of_month: 1,
    time: '08:00',
    timezone: 'America/New_York',
  },
  enabled: true,
  running: false,
  next_run_at: '2030-01-01T13:00:00Z',
  last_run: null,
  ...changes,
})

function stubBackend(digests: Digest[], extra: Partial<DigestList> = {}, configs = CONFIGS) {
  const requests: { method: string; url: string; body: unknown }[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      const method = init?.method ?? 'GET'
      const body = init?.body ? JSON.parse(String(init.body)) : undefined
      if (url.startsWith('/api/digests')) {
        if (method === 'GET')
          return json({
            available: true,
            reason: '',
            email: 'me@example.com',
            min_hours: 6,
            digests,
            ...extra,
          })
        requests.push({ method, url, body })
        if (method === 'POST' && url === '/api/digests') {
          digests.push(digest({ id: 'new', ...body }))
          return json(digests.at(-1), 201)
        }
        if (url.endsWith('/run')) digests[0].running = true
        if (method === 'PATCH') Object.assign(digests[0], body)
        if (method === 'DELETE') {
          digests.splice(0, 1)
          return new Response(null, { status: 204 })
        }
        return json(digests[0])
      }
      if (url === '/api/me') return json({ id: 'u1', display_name: 'me', created_at: '' })
      if (url === '/api/search/configs') return json(configs)
      if (url === '/api/statuses') return json({ job: {}, person: {} })
      if (url === '/api/pins') return json({ company: {}, job: {}, person: {} })
      if (url === '/api/searches' || url === '/api/search/boards') return json([])
      return json(null)
    }),
  )
  return requests
}

afterEach(() => {
  vi.unstubAllGlobals()
  window.location.hash = ''
})

function open() {
  window.location.hash = '#/digests'
  render(<App />)
  return userEvent.setup()
}

describe('Digests page', () => {
  it('starts a weekly digest', async () => {
    const requests = stubBackend([])
    const user = open()
    await user.click(await screen.findByRole('button', { name: 'Set up a digest' }))
    await user.selectOptions(screen.getByLabelText('Saved search'), 'Biotech')
    await user.selectOptions(screen.getByLabelText('How often'), 'weekly')
    for (const pressed of screen.getAllByRole('button', { pressed: true, name: /day$/ }))
      await user.click(pressed)
    expect(screen.getByText('Pick at least one day.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Start digest' })).toBeDisabled()
    await user.click(screen.getByRole('button', { name: 'Friday' }))
    await user.click(screen.getByRole('button', { name: 'Start digest' }))
    await waitFor(() => expect(requests).toHaveLength(1))
    expect(requests[0].body).toMatchObject({
      config_id: 'c2',
      schedule: { every: 1, unit: 'week', weekdays: [4], time: '08:00' },
    })
    expect(await screen.findByText(/Every week on Friday/)).toBeInTheDocument()
  })

  it('takes a custom interval and holds it to the limits', async () => {
    const requests = stubBackend([])
    const user = open()
    await user.click(await screen.findByRole('button', { name: 'Set up a digest' }))
    await user.selectOptions(screen.getByLabelText('How often'), 'custom')
    const every = screen.getByLabelText('Every')
    await user.clear(every)
    await user.type(every, '3')
    expect(screen.getByText(/Every 3 days at/)).toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText('Unit'), 'hours')
    expect(every).toHaveValue(6)
    await user.clear(every)
    await user.type(every, '2')
    expect(screen.getByText('Enter a whole number from 6 to 168.')).toBeInTheDocument()
    await user.clear(every)
    await user.type(every, '12')
    await user.click(screen.getByRole('button', { name: 'Start digest' }))
    await waitFor(() => expect(requests).toHaveLength(1))
    expect(requests[0].body).toMatchObject({ schedule: { every: 12, unit: 'hour' } })
  })

  it('sends now, pauses and deletes', async () => {
    const requests = stubBackend([digest()])
    const user = open()
    await user.click(await screen.findByRole('button', { name: 'Pause NYC data' }))
    await user.click(await screen.findByRole('button', { name: 'Resume NYC data' }))
    await screen.findByRole('button', { name: 'Pause NYC data' })
    await user.click(screen.getByRole('button', { name: 'Send NYC data now' }))
    expect(await screen.findByText('Running')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Delete NYC data' }))
    await user.click(screen.getByRole('button', { name: 'Confirm delete NYC data' }))
    expect(await screen.findByRole('button', { name: 'Set up a digest' })).toBeInTheDocument()
    expect(requests.map((r) => `${r.method} ${r.url}`)).toEqual([
      'PATCH /api/digests/d1',
      'PATCH /api/digests/d1',
      'POST /api/digests/d1/run',
      'DELETE /api/digests/d1',
    ])
  })

  it('shows why the last run failed', async () => {
    const last_run = {
      at: '2026-12-20T13:00:00Z',
      status: 'failed' as const,
      detail: 'Domain not verified',
      jobs: 0,
      people: 0,
    }
    stubBackend([digest({ last_run })])
    open()
    expect(await screen.findByText(/Domain not verified/)).toBeInTheDocument()
  })

  it('says so when email is not set up', async () => {
    stubBackend([], { available: false, reason: "Email isn't set up on this server yet." })
    open()
    expect(await screen.findByText(/isn't set up/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Set up a digest' })).toBeNull()
  })

  it('points to the search form when nothing is saved', async () => {
    stubBackend([], {}, [])
    open()
    expect(await screen.findByRole('link', { name: 'Go to search' })).toBeInTheDocument()
  })

  it('opens from a saved search with it picked', async () => {
    stubBackend([])
    render(<App />)
    const user = userEvent.setup()
    const panel = await screen.findByRole('region', { name: 'Saved searches' })
    await user.click(
      await within(panel).findByRole('button', { name: 'Email me Biotech on a schedule' }),
    )
    expect(await screen.findByLabelText('Saved search')).toHaveValue('c2')
  })
})
