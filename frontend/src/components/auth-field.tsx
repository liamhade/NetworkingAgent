import { useId } from 'react'

interface AuthFieldProps {
  label: string
  type: 'email' | 'password'
  autoComplete: string
  value: string
  onChange: (value: string) => void
  hint?: string
  /** What's wrong with the value; shown instead of the hint. */
  problem?: string
}

/** A labelled input on the login and register pages. */
export function AuthField({ label, value, onChange, hint, problem, ...input }: AuthFieldProps) {
  const id = useId()
  const note = problem || hint
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        {...input}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        aria-describedby={note ? `${id}-note` : undefined}
        aria-invalid={problem ? true : undefined}
        required
      />
      {note && (
        <div className={problem ? 'hint err' : 'hint'} id={`${id}-note`}>
          {note}
        </div>
      )}
    </div>
  )
}
