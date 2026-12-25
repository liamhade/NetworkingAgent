import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '@/api'
import { EmailsProvider } from '@/components/emails-provider'
import { PersonEmail } from '@/components/person-email'

vi.mock('@/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api')>()),
  getEmails: vi.fn(),
  lookupEmail: vi.fn(),
}))

const m = vi.mocked(api)
const KEY = 'person:linkedin:jane'
const found = (email_status = 'verified'): api.EmailResult => ({
  status: 'found',
  email: 'jane@acme.com',
  email_status,
  looked_up_at: '2026-12-01T00:00:00Z',
})

const show = () =>
  render(
    <EmailsProvider>
      <PersonEmail personKey={KEY} name="Jane" />
    </EmailsProvider>,
  )
const button = () => screen.findByRole('button', { name: "Get Jane's email" })

beforeEach(() => {
  m.getEmails.mockReset().mockResolvedValue({ available: true, results: {} })
  m.lookupEmail.mockReset()
})

describe('PersonEmail', () => {
  it('looks up only on click, then shows the address with mailto and copy', async () => {
    m.lookupEmail.mockResolvedValue(found())
    const user = userEvent.setup()
    show()
    const get = await button()
    expect(m.lookupEmail).not.toHaveBeenCalled()
    await user.click(get)
    expect(await screen.findByRole('link', { name: 'jane@acme.com' })).toHaveAttribute(
      'href',
      'mailto:jane@acme.com',
    )
    expect(screen.queryByText('verified')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: "Copy Jane's email" }))
    expect(await navigator.clipboard.readText()).toBe('jane@acme.com')
  })

  it('shows a saved address and its status, even without a key', async () => {
    m.getEmails.mockResolvedValue({ available: false, results: { [KEY]: found('extrapolated') } })
    show()
    expect(await screen.findByText('extrapolated')).toBeInTheDocument()
  })

  it('has no button without a key', async () => {
    m.getEmails.mockResolvedValue({ available: false, results: {} })
    show()
    await vi.waitFor(() => expect(m.getEmails).toHaveBeenCalled())
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  it('says when there is no email', async () => {
    m.lookupEmail.mockResolvedValue({ ...found(), status: 'not_found', email: '' })
    const user = userEvent.setup()
    show()
    await user.click(await button())
    expect(await screen.findByText('No work email found for Jane.')).toBeInTheDocument()
  })

  it('explains a failure and allows another try', async () => {
    m.lookupEmail.mockRejectedValue(new Error('The Apollo account is out of credits.'))
    const user = userEvent.setup()
    show()
    await user.click(await button())
    expect(await screen.findByRole('alert')).toHaveTextContent('out of credits')
    expect(await button()).toBeEnabled()
  })

  it('cannot be clicked again while looking up', async () => {
    m.lookupEmail.mockReturnValue(new Promise(() => {}))
    const user = userEvent.setup()
    show()
    await user.click(await button())
    expect(await button()).toBeDisabled()
    expect(m.lookupEmail).toHaveBeenCalledTimes(1)
  })
})
