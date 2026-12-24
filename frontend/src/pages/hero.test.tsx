import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '@/api'
import { Hero } from '@/pages/hero'
import { BOARDS } from '@/test/boards'

vi.mock('@/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api')>()),
  getSearchBoards: vi.fn(),
  parseResume: vi.fn(),
  getSavedResume: vi.fn(),
}))

const getSearchBoards = vi.mocked(api.getSearchBoards)

beforeEach(() => {
  getSearchBoards.mockResolvedValue(BOARDS)
  // jsdom has no ResizeObserver (the resume upload box measures itself with one).
  vi.stubGlobal(
    'ResizeObserver',
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  )
})

const filled: api.SearchRequest = {
  background: 'Data analyst',
  location: 'NYC',
  looking_for: 'Analytics roles',
}

describe('Hero search boards', () => {
  it('sends the default boards config with the search', async () => {
    const onSubmit = vi.fn()
    const user = userEvent.setup()
    render(<Hero initial={filled} onSubmit={onSubmit} />)
    await screen.findByText('2 of 3 boards on')
    await user.click(screen.getByRole('button', { name: /find opportunities/i }))
    expect(onSubmit).toHaveBeenCalledWith({
      ...filled,
      boards: {
        builtin_nyc: { enabled: true, max_jobs: 45 },
        greenhouse: { enabled: true, max_jobs: 8 },
        usajobs: { enabled: false, max_jobs: 20 },
      },
    })
  })

  it('sends the edited boards config', async () => {
    const onSubmit = vi.fn()
    const user = userEvent.setup()
    render(<Hero initial={filled} onSubmit={onSubmit} />)
    await user.click(await screen.findByRole('button', { name: /search boards/i }))
    await user.click(screen.getByRole('switch', { name: 'Built In NYC' }))
    const field = screen.getByRole('textbox', { name: 'Jobs from Greenhouse' })
    await user.clear(field)
    await user.type(field, '12')
    await user.tab()
    await user.click(screen.getByRole('button', { name: /find opportunities/i }))
    expect(onSubmit).toHaveBeenCalledWith({
      ...filled,
      boards: {
        builtin_nyc: { enabled: false, max_jobs: 45 },
        greenhouse: { enabled: true, max_jobs: 12 },
        usajobs: { enabled: false, max_jobs: 20 },
      },
    })
  })

  it('shows the boards of a reopened search', async () => {
    const user = userEvent.setup()
    const initial = {
      ...filled,
      boards: { greenhouse: { enabled: false, max_jobs: 3 } },
    }
    render(<Hero initial={initial} onSubmit={vi.fn()} />)
    await user.click(await screen.findByRole('button', { name: /search boards/i }))
    expect(screen.getByRole('switch', { name: 'Greenhouse' })).not.toBeChecked()
    expect(screen.getByRole('textbox', { name: 'Jobs from Greenhouse' })).toHaveValue('3')
  })

  it('blocks the search while every board is off', async () => {
    const user = userEvent.setup()
    render(<Hero initial={filled} onSubmit={vi.fn()} />)
    await user.click(await screen.findByRole('button', { name: /search boards/i }))
    await user.click(screen.getByRole('switch', { name: 'Built In NYC' }))
    await user.click(screen.getByRole('switch', { name: 'Greenhouse' }))
    expect(screen.getByRole('button', { name: /find opportunities/i })).toBeDisabled()
  })

  it('still searches if the board list fails to load', async () => {
    getSearchBoards.mockRejectedValue(new Error('down'))
    const onSubmit = vi.fn()
    const user = userEvent.setup()
    render(<Hero initial={filled} onSubmit={onSubmit} />)
    await screen.findByText('Could not load the board list')
    await user.click(screen.getByRole('button', { name: /find opportunities/i }))
    expect(onSubmit).toHaveBeenCalledWith(filled)
  })
})

describe('Hero schools', () => {
  it('sends the schools typed in the box', async () => {
    const onSubmit = vi.fn()
    const user = userEvent.setup()
    render(<Hero initial={filled} onSubmit={onSubmit} />)
    await screen.findByText('2 of 3 boards on')
    await user.type(screen.getByRole('textbox', { name: 'School(s)' }), 'Cornell University; MIT')
    await user.click(screen.getByRole('button', { name: /find opportunities/i }))
    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({ education: ['Cornell University', 'MIT'] }),
    )
  })

  it('shows the schools of a reopened search', async () => {
    render(<Hero initial={{ ...filled, education: ['Cornell University'] }} onSubmit={vi.fn()} />)
    expect(await screen.findByRole('textbox', { name: 'School(s)' })).toHaveValue(
      'Cornell University',
    )
  })
})

describe('Hero companies and roles', () => {
  const companies = () => screen.getByRole('textbox', { name: /companies/i })
  const roles = () => screen.getByRole('textbox', { name: /roles/i })
  const submit = () => screen.getByRole('button', { name: /find opportunities/i })

  it('sends them, including text that was never turned into a chip', async () => {
    const onSubmit = vi.fn()
    const user = userEvent.setup()
    render(<Hero initial={filled} onSubmit={onSubmit} />)
    await screen.findByText('2 of 3 boards on')
    await user.type(roles(), 'Data Analyst')
    await user.type(companies(), 'Ramp{Enter}Datadog')
    expect(onSubmit).not.toHaveBeenCalled()
    await user.click(submit())
    expect(onSubmit).toHaveBeenCalledTimes(1)
    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({ companies: ['Ramp', 'Datadog'], roles: ['Data Analyst'] }),
    )
  })

  it('says what the current combination returns', async () => {
    const user = userEvent.setup()
    render(<Hero initial={filled} onSubmit={vi.fn()} />)
    expect(await screen.findByText(/any company and role that fits/)).toBeInTheDocument()
    await user.type(companies(), 'Ramp{Enter}')
    expect(screen.getByText('Returns only open positions at Ramp, in any role.')).toBeInTheDocument()
    await user.type(roles(), 'Data Analyst{Enter}')
    expect(
      screen.getByText('Returns only positions at Ramp that are similar to “Data Analyst”.'),
    ).toBeInTheDocument()
  })

  it('shows the ones of a reopened search and reports changes for the draft', async () => {
    const onChange = vi.fn()
    const user = userEvent.setup()
    render(
      <Hero
        initial={{ ...filled, companies: ['Ramp'], roles: ['Data Analyst'] }}
        onSubmit={vi.fn()}
        onChange={onChange}
      />,
    )
    await user.click(await screen.findByRole('button', { name: 'Remove Ramp' }))
    expect(onChange).toHaveBeenLastCalledWith(
      expect.objectContaining({ companies: [], roles: ['Data Analyst'] }),
    )
  })
})

describe('Hero resume and goal', () => {
  const GUESS = 'Software engineering roles'
  const upload = async (initial: api.SearchRequest) => {
    vi.mocked(api.parseResume).mockResolvedValue({
      background: 'I am an engineer.',
      location: 'Chicago, IL',
      looking_for: GUESS,
      education: [],
    })
    vi.mocked(api.getSavedResume).mockResolvedValue(null)
    const user = userEvent.setup()
    render(<Hero initial={initial} onSubmit={vi.fn()} />)
    await user.upload(
      screen.getByLabelText('Resume PDF'),
      new File(['%PDF'], 'cv.pdf', { type: 'application/pdf' }),
    )
    await screen.findByDisplayValue('I am an engineer.')
    return user
  }
  const goal = () => screen.getByLabelText(/What you are looking for/)

  it('keeps the goal and location the user typed', async () => {
    await upload({ background: '', location: 'New York', looking_for: 'Museum exhibits' })
    expect(goal()).toHaveValue('Museum exhibits')
    expect(screen.getByLabelText('Location')).toHaveValue('New York')
    expect(screen.queryByRole('button', { name: 'Use this' })).toBeNull()
  })

  it('offers its guess for an empty goal, and says so once it is used', async () => {
    const user = await upload({ background: '', location: '', looking_for: '' })
    expect(goal()).toHaveValue('')
    expect(screen.getByLabelText('Location')).toHaveValue('Chicago, IL')
    await user.click(screen.getByRole('button', { name: 'Use this' }))
    expect(goal()).toHaveValue(GUESS)
    expect(screen.getByText(/guessed from your past jobs/)).toBeInTheDocument()
    await user.type(goal(), ' at museums')
    expect(screen.queryByText(/guessed from your past jobs/)).toBeNull()
  })
})
