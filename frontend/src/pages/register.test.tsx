import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { AuthGate } from '@/components/auth-gate'
import { RegisterPage } from '@/pages/register'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

afterEach(() => {
  vi.unstubAllGlobals()
  window.history.replaceState(null, '', '/')
})

describe('RegisterPage', () => {
  it('creates an account once the password is long enough and repeated', async () => {
    const fetchMock = vi.fn().mockResolvedValue(json({ access: 'none' }))
    vi.stubGlobal('fetch', fetchMock)
    const onSignedIn = vi.fn()
    render(<RegisterPage onSignedIn={onSignedIn} />)
    const submit = screen.getByRole('button', { name: 'Register' })

    await userEvent.type(screen.getByLabelText('Email'), 'a@x.com')
    await userEvent.type(screen.getByLabelText('Password'), 'short')
    await userEvent.type(screen.getByLabelText('Confirm password'), 'short')
    expect(submit).toBeDisabled() // under 8 characters

    await userEvent.type(screen.getByLabelText('Password'), 'enough')
    expect(screen.getByText('The passwords don’t match.')).toBeTruthy()
    expect(submit).toBeDisabled()

    await userEvent.type(screen.getByLabelText('Confirm password'), 'enough')
    await userEvent.click(submit)
    expect(fetchMock.mock.calls[0][0]).toBe('/api/auth/signup')
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({
      email: 'a@x.com',
      password: 'shortenough',
    })
    expect(onSignedIn).toHaveBeenCalled()
  })

  it('offers Google only when configured', () => {
    const { unmount } = render(<RegisterPage onSignedIn={vi.fn()} />)
    expect(screen.queryByRole('link', { name: 'Register with Google' })).toBeNull()
    unmount()
    render(<RegisterPage onSignedIn={vi.fn()} googleUrl="https://x.test/start" />)
    const link = screen.getByRole('link', { name: 'Register with Google' })
    expect(link.getAttribute('href')).toBe('https://x.test/start')
  })
})

describe('moving between login and register', () => {
  function stubServer(localDev = false) {
    let signedIn = false
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input)
        if (url === '/api/auth/config') return json({ enabled: true, local_dev: localDev })
        if (url === '/api/auth/signup' || url === '/api/auth/login') {
          signedIn = true
          return json({ access: 'approved' })
        }
        return signedIn ? json({ id: 'u1' }) : json({ detail: 'x' }, 401)
      }),
    )
  }

  it('goes from login to register and into the site', async () => {
    stubServer()
    render(<AuthGate>app content</AuthGate>)
    await userEvent.click(await screen.findByRole('link', { name: 'Create an account' }))
    expect(await screen.findByRole('heading', { name: 'Create an account' })).toBeTruthy()

    await userEvent.type(screen.getByLabelText('Email'), 'a@x.com')
    await userEvent.type(screen.getByLabelText('Password'), 'long enough')
    await userEvent.type(screen.getByLabelText('Confirm password'), 'long enough')
    await userEvent.click(screen.getByRole('button', { name: 'Register' }))
    expect(await screen.findByText('app content')).toBeTruthy()
    expect(window.location.hash).toBe('#/')
  })

  it('keeps the page they were going to', async () => {
    stubServer()
    window.history.replaceState(null, '', '/#/jobs')
    render(<AuthGate>app content</AuthGate>)
    await userEvent.type(await screen.findByLabelText('Email'), 'a@x.com')
    await userEvent.type(screen.getByLabelText('Password'), 'secret')
    await userEvent.click(screen.getByRole('button', { name: 'Log in' }))
    await waitFor(() => expect(screen.getByText('app content')).toBeTruthy())
    expect(window.location.hash).toBe('#/jobs')
  })

  it('has nothing to register in local dev mode', async () => {
    stubServer(true)
    window.history.replaceState(null, '', '/#/register')
    render(<AuthGate>app content</AuthGate>)
    expect(await screen.findByRole('button', { name: 'Log in' })).toBeTruthy()
  })
})
