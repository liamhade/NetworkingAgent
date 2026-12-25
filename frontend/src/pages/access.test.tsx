import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { getCurrentUser, type AccessState } from '@/api'
import { AuthGate } from '@/components/auth-gate'

/** The page an unapproved account sees, through `AuthGate`, with `fetch` stubbed. */

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

const state = (extra: Partial<AccessState> = {}): AccessState => ({
  status: 'none',
  email: 'a@x.com',
  emailed: false,
  resend_at: null,
  problem: '',
  ...extra,
})

function stubBackend(initial: AccessState, onRequest: AccessState = initial) {
  const server = { access: initial, calls: [] as string[] }
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      server.calls.push(`${init?.method ?? 'GET'} ${url}`)
      if (url === '/api/auth/config') return json({ enabled: true })
      if (url === '/api/auth/logout') return new Response(null, { status: 204 })
      if (url === '/api/access/request') return json((server.access = onRequest))
      if (url === '/api/access') return json(server.access)
      if (server.access.status === 'approved') return json({ id: 'u1', display_name: 'a@x.com' })
      return json({ detail: 'no', access: server.access.status }, 403)
    }),
  )
  return server
}

const open = () => render(<AuthGate>app content</AuthGate>)

afterEach(() => vi.unstubAllGlobals())

describe('access page', () => {
  it('requests access only when asked, then waits', async () => {
    const later = '2030-01-02T10:00:00Z'
    const server = stubBackend(
      state(),
      state({ status: 'pending', emailed: true, resend_at: later }),
    )
    open()
    const button = await screen.findByRole('button', { name: 'Request access' })
    expect(server.calls).not.toContain('POST /api/access/request')

    await userEvent.click(button)
    expect(await screen.findByRole('heading', { name: 'Waiting for approval' })).toBeTruthy()
    expect(screen.getByText(/We emailed the owner/).textContent).toContain('send another after')
    expect(screen.queryByRole('button', { name: /Email the owner/ })).toBeNull()
    expect(screen.queryByText('app content')).toBeNull()

    await userEvent.click(screen.getByRole('button', { name: 'Check again' }))
    expect(await screen.findByText(/Not approved yet/)).toBeTruthy()
    server.access = state({ status: 'approved' })
    await userEvent.click(screen.getByRole('button', { name: 'Check again' }))
    expect(await screen.findByText('app content')).toBeTruthy()
  })

  it('says when the email did not go, and lets them retry', async () => {
    const failed = state({ status: 'pending', problem: 'We couldn’t email the owner.' })
    stubBackend(state(), failed)
    open()
    await userEvent.click(await screen.findByRole('button', { name: 'Request access' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('couldn’t email')
    expect(screen.getByRole('button', { name: 'Email the owner again' })).toBeEnabled()
  })

  it('shows a refusal with only a way out', async () => {
    stubBackend(state({ status: 'denied' }))
    open()
    expect(await screen.findByRole('heading', { name: 'Access declined' })).toBeTruthy()
    expect(screen.queryByRole('button', { name: /access|again/i })).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Sign out' }))
    expect(await screen.findByRole('button', { name: 'Sign in' })).toBeTruthy()
  })

  it('takes over from the app when access is removed', async () => {
    const server = stubBackend(state({ status: 'approved' }))
    open()
    expect(await screen.findByText('app content')).toBeTruthy()
    server.access = state({ status: 'denied' })
    await getCurrentUser().catch(() => {})
    expect(await screen.findByRole('heading', { name: 'Access declined' })).toBeTruthy()
  })
})
