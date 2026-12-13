import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { TokenInput } from '@/components/token-input'
import { splitCompanies, splitRoles, takeCompanies } from '@/utils/targets'

function Companies({ initial = [], max = 10 }: { initial?: string[]; max?: number }) {
  const [value, setValue] = useState(initial)
  return (
    <TokenInput
      label="Companies"
      noun="company"
      plural="companies"
      hint="hint"
      placeholder="Ramp"
      value={value}
      onChange={setValue}
      max={max}
      maxLength={200}
      split={splitCompanies}
      take={takeCompanies}
    />
  )
}

function Roles() {
  const [value, setValue] = useState<string[]>([])
  return (
    <TokenInput
      label="Roles"
      noun="role"
      plural="roles"
      hint="hint"
      placeholder="Data Analyst"
      value={value}
      onChange={setValue}
      max={5}
      maxLength={50}
      split={splitRoles}
      multiline
    />
  )
}

const chips = () => screen.queryAllByRole('listitem').map((chip) => chip.title)
const field = () => screen.getByRole('textbox')

describe('TokenInput', () => {
  it('adds on Enter without submitting the form', async () => {
    const onSubmit = vi.fn((event: React.FormEvent) => event.preventDefault())
    const user = userEvent.setup()
    render(
      <form onSubmit={onSubmit}>
        <Companies />
        <button type="submit">Go</button>
      </form>,
    )
    await user.type(field(), 'Ramp{Enter}{Enter}')
    expect(chips()).toEqual(['Ramp'])
    expect(field()).toHaveValue('')
    expect(onSubmit).not.toHaveBeenCalled()
  })

  it('adds on leaving the field', async () => {
    const user = userEvent.setup()
    render(<Companies />)
    await user.type(field(), 'Ramp')
    await user.tab()
    expect(chips()).toEqual(['Ramp'])
  })

  it('separates at commas but keeps "Acme, Inc." together', async () => {
    const user = userEvent.setup()
    render(<Companies />)
    await user.type(field(), 'Ramp, Acme, Inc., Datadog{Enter}')
    expect(chips()).toEqual(['Ramp', 'Acme, Inc.', 'Datadog'])
  })

  it('separates a pasted list, and says what the limit left out', async () => {
    const user = userEvent.setup()
    render(<Companies max={3} />)
    await user.click(field())
    await user.paste('Ramp\nDatadog, ramp, Stripe, Notion')
    expect(chips()).toEqual(['Ramp', 'Datadog', 'Stripe'])
    expect(screen.getByText('1 left out: the limit is 3 companies.')).toBeInTheDocument()
    expect(field()).toHaveAttribute('readonly')
    await user.keyboard('{Backspace}')
    expect(chips()).toEqual(['Ramp', 'Datadog'])
    expect(field()).not.toHaveAttribute('readonly')
  })

  it('removes with the button and with Backspace in an empty field only', async () => {
    const user = userEvent.setup()
    render(<Companies initial={['Ramp', 'Datadog', 'Stripe']} />)
    await user.click(screen.getByRole('button', { name: 'Remove Datadog' }))
    expect(chips()).toEqual(['Ramp', 'Stripe'])
    expect(field()).toHaveFocus()
    await user.type(field(), 'x{Backspace}')
    expect(chips()).toEqual(['Ramp', 'Stripe'])
    await user.keyboard('{Backspace}')
    expect(chips()).toEqual(['Ramp'])
  })

  it('does not add a company twice', async () => {
    const user = userEvent.setup()
    render(<Companies initial={['Ramp']} />)
    await user.type(field(), 'ramp{Enter}')
    expect(chips()).toEqual(['Ramp'])
    expect(screen.getByText('That company is already added.')).toBeInTheDocument()
  })

  it('keeps a pasted description as one role', async () => {
    const user = userEvent.setup()
    render(<Roles />)
    await user.click(field())
    await user.paste('Own reporting, dashboards\nand SQL')
    expect(chips()).toEqual([])
    await user.keyboard('{Enter}')
    expect(chips()).toEqual(['Own reporting, dashboards\nand SQL'])
  })

  it('cuts a description that is too long and says so', async () => {
    const user = userEvent.setup()
    render(<Roles />)
    await user.click(field())
    await user.paste('y'.repeat(80))
    expect(chips()).toEqual(['y'.repeat(50)])
    expect(screen.getByText('Cut to 50 characters.')).toBeInTheDocument()
  })
})
