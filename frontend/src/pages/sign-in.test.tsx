import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { UNAUTHORIZED_EVENT } from '@/api'
import { AppShell } from '@/components/app-shell'
import { AuthGate } from '@/components/auth-gate'
import { SignInPage } from '@/pages/sign-in'

const USER = { id: 'u1', display_name: 'a@x.com', created_at: '2026-11-24T00:00:00Z' }

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

afterEach(() => vi.unstubAllGlobals())

describe('SignInPage', () => {
  it('signs in with email and password', async () => {
    const fetchMock = vi.fn().mockResolvedValue(json(USER))
    vi.stubGlobal('fetch', fetchMock)
    const onSignedIn = vi.fn()
    render(<SignInPage onSignedIn={onSignedIn} />)

    await userEvent.type(screen.getByLabelText('Email'), 'a@x.com')
    await userEvent.type(screen.getByLabelText('Password'), 'secret')
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))

    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('/api/auth/login')
    expect(JSON.parse(init.body)).toEqual({ email: 'a@x.com', password: 'secret' })
    expect(onSignedIn).toHaveBeenCalled()
  })

  it('creates an account with a long enough password', async () => {
    const fetchMock = vi.fn().mockResolvedValue(json({ access: 'none' }))
    vi.stubGlobal('fetch', fetchMock)
    const onSignedIn = vi.fn()
    render(<SignInPage onSignedIn={onSignedIn} />)

    await userEvent.click(screen.getByRole('button', { name: 'Create an account' }))
    await userEvent.type(screen.getByLabelText('Email'), 'a@x.com')
    await userEvent.type(screen.getByLabelText('Password'), 'short')
    const submit = screen.getByRole('button', { name: 'Create account' })
    expect(submit).toBeDisabled() // password under 8 characters

    await userEvent.type(screen.getByLabelText('Password'), 'enough')
    await userEvent.click(submit)
    expect(fetchMock.mock.calls[0][0]).toBe('/api/auth/signup')
    expect(onSignedIn).toHaveBeenCalled()
  })

  it('shows why signing in failed', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(json({ detail: 'Wrong email or password.' }, 401)),
    )
    render(<SignInPage onSignedIn={vi.fn()} />)
    await userEvent.type(screen.getByLabelText('Email'), 'a@x.com')
    await userEvent.type(screen.getByLabelText('Password'), 'nope')
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Wrong email or password.')
  })
})

describe('Continue with Google', () => {
  afterEach(() => window.history.replaceState(null, '', '/'))

  it('links to the server, only when configured', () => {
    const { unmount } = render(<SignInPage onSignedIn={vi.fn()} />)
    expect(screen.queryByRole('link', { name: 'Continue with Google' })).toBeNull()
    unmount()
    render(<SignInPage onSignedIn={vi.fn()} googleUrl="https://x.test/api/auth/google/start" />)
    const link = screen.getByRole('link', { name: 'Continue with Google' })
    expect(link.getAttribute('href')).toBe('https://x.test/api/auth/google/start')
  })

  it('explains a failed attempt once, never echoing the URL', () => {
    window.history.replaceState(null, '', '/?signin_error=cancelled')
    const { unmount } = render(<SignInPage onSignedIn={vi.fn()} />)
    expect(screen.getByRole('alert')).toHaveTextContent('Google sign-in was cancelled.')
    expect(window.location.search).toBe('')
    unmount()

    window.history.replaceState(null, '', '/?signin_error=<b>call%20this%20number</b>')
    render(<SignInPage onSignedIn={vi.fn()} />)
    expect(screen.getByRole('alert')).toHaveTextContent('Google sign-in didn’t work.')
  })
})

describe('AuthGate', () => {
  it('shows the app without accounts (development)', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ enabled: false })))
    render(<AuthGate>app content</AuthGate>)
    expect(await screen.findByText('app content')).toBeInTheDocument()
  })

  it('asks signed-out users to sign in, and returns there on any 401', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(json({ enabled: true }))
      .mockResolvedValueOnce(json(USER)) // /api/me: signed in
    vi.stubGlobal('fetch', fetchMock)
    render(<AuthGate>app content</AuthGate>)
    expect(await screen.findByText('app content')).toBeInTheDocument()

    window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))
    expect(await screen.findByRole('button', { name: 'Sign in' })).toBeInTheDocument()
    expect(screen.queryByText('app content')).not.toBeInTheDocument()
  })
})

describe('SignInPage in LOCAL_DEV_MODE', () => {
  it('says so and signs in with empty fields', async () => {
    const fetchMock = vi.fn().mockResolvedValue(json({ ...USER, id: 'TEST_USER' }))
    vi.stubGlobal('fetch', fetchMock)
    const onSignedIn = vi.fn()
    render(<SignInPage onSignedIn={onSignedIn} localDev />)

    expect(screen.getByRole('note').textContent).toContain('TEST_USER')
    expect(screen.queryByRole('button', { name: 'Create an account' })).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))

    expect(fetchMock.mock.calls[0][0]).toBe('/api/auth/login')
    expect(onSignedIn).toHaveBeenCalled()
  })

  it('shows the sign-in page first and hides Change password once in', async () => {
    let signedIn = false
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input)
        if (url === '/api/auth/config')
          return json({ enabled: true, local_dev: true })
        if (url === '/api/auth/login') {
          signedIn = true
          return json(USER)
        }
        if (url === '/api/me') return signedIn ? json(USER) : json({ detail: 'x' }, 401)
        return json(null)
      }),
    )
    render(
      <AuthGate>
        <AppShell
          view="search"
          user={{ ...USER, display_name: 'Test User' }}
          theme="light"
          onThemeChange={() => {}}
          sidebar={null}
          sidebarOpen={false}
          onSidebarOpenChange={() => {}}
        >
          <p>app</p>
        </AppShell>
      </AuthGate>,
    )
    await userEvent.click(await screen.findByRole('button', { name: 'Sign in' }))
    expect(await screen.findByText('app')).toBeTruthy()
    await userEvent.click(screen.getByRole('button', { name: 'Account menu: Test User' }))
    expect(screen.getByRole('menuitem', { name: 'Sign out' })).toBeTruthy()
    expect(screen.queryByRole('menuitem', { name: 'Change password' })).toBeNull()
  })
})
