import { useId, useRef, useState, type ClipboardEvent, type KeyboardEvent } from 'react'
import { Icon } from '@/components/icon'
import type { Split } from '@/utils/targets'

interface TokenInputProps {
  label: string
  /** What one entry is called in messages and button labels, e.g. "company". */
  noun: string
  plural: string
  hint: string
  placeholder: string
  value: string[]
  onChange: (value: string[]) => void
  /** Most entries, and most characters in one. */
  max: number
  maxLength: number
  /** Every entry in a finished text (Enter, leaving the field, a paste with line breaks). */
  split: (text: string) => string[]
  /** Finished entries while typing, e.g. after a comma. Leave out when only Enter separates. */
  take?: (text: string) => Split
  /** Let one entry span several lines, as a pasted description does. */
  multiline?: boolean
}

/** A labelled text field that turns what is typed into removable chips. */
export function TokenInput({
  label,
  noun,
  plural,
  hint,
  placeholder,
  value,
  onChange,
  max,
  maxLength,
  split,
  take,
  multiline,
}: TokenInputProps) {
  const id = useId()
  const field = useRef<HTMLInputElement & HTMLTextAreaElement>(null)
  const [text, setText] = useState('')
  const [notice, setNotice] = useState<string | null>(null)
  const full = value.length >= max

  /** Add entries, skipping repeats and whatever is over the limits, and say so. */
  const add = (names: string[]) => {
    const seen = new Set(value.map((name) => name.toLowerCase()))
    const fresh: string[] = []
    let problem: string | null = null
    for (const raw of names) {
      const name = raw.slice(0, maxLength).trim()
      if (raw.length > maxLength) problem = `Cut to ${maxLength.toLocaleString('en-US')} characters.`
      if (!name) continue
      if (seen.has(name.toLowerCase())) {
        problem ??= `That ${noun} is already added.`
        continue
      }
      seen.add(name.toLowerCase())
      fresh.push(name)
    }
    const room = max - value.length
    if (fresh.length > room) problem = `${fresh.length - room} left out: the limit is ${max} ${plural}.`
    setNotice(problem)
    if (fresh.length && room > 0) onChange([...value, ...fresh.slice(0, room)])
  }

  const commit = () => {
    if (!text.trim()) return setText('')
    add(split(text))
    setText('')
  }

  const type = (typed: string) => {
    setNotice(null)
    const { names, rest } = take?.(typed) ?? { names: [], rest: typed }
    if (names.length) add(names)
    setText(rest)
  }

  const remove = (name: string) => {
    setNotice(null)
    onChange(value.filter((entry) => entry !== name))
  }

  const onKeyDown = (event: KeyboardEvent) => {
    if (event.nativeEvent.isComposing) return
    if (event.key === 'Enter' && !(multiline && event.shiftKey)) {
      event.preventDefault() // Never submits the form.
      commit()
    } else if (event.key === 'Backspace' && !text && value.length) {
      event.preventDefault()
      remove(value[value.length - 1])
    }
  }

  const onPaste = (event: ClipboardEvent<HTMLInputElement & HTMLTextAreaElement>) => {
    const pasted = event.clipboardData.getData('text')
    const { selectionStart, selectionEnd } = event.currentTarget
    const whole = text.slice(0, selectionStart ?? 0) + pasted + text.slice(selectionEnd ?? 0)
    const severalNames = !multiline && split(whole).length > 1
    if (full || (!severalNames && whole.length <= maxLength)) return
    // Several entries, or more than fits: the browser would silently cut the text.
    event.preventDefault()
    add(split(whole))
    setText('')
  }

  const shared = {
    id,
    ref: field,
    value: text,
    maxLength,
    readOnly: full,
    placeholder: value.length ? '' : placeholder,
    'aria-describedby': `${id}-hint ${id}-notice`,
    onKeyDown,
    onPaste,
    onBlur: commit,
  }

  return (
    <div className="field">
      <label htmlFor={id}>
        {label} <span className="pill neu">Optional</span>
      </label>
      {/* Clicking the box's empty space focuses the field, as in a plain input. */}
      <div
        className="token-box"
        onMouseDown={(event) => {
          if (event.target !== event.currentTarget) return
          event.preventDefault()
          field.current?.focus()
        }}
      >
        {value.length > 0 && (
          <ul className="tokens" aria-label={label}>
            {value.map((name) => (
              <li key={name} className="chip" title={name}>
                <span>{name}</span>
                <button
                  type="button"
                  aria-label={`Remove ${name}`}
                  onClick={() => {
                    remove(name)
                    field.current?.focus()
                  }}
                >
                  <Icon name="x" size="sm" />
                </button>
              </li>
            ))}
          </ul>
        )}
        {multiline ? (
          <textarea rows={1} {...shared} onChange={(event) => type(event.target.value)} />
        ) : (
          <input type="text" {...shared} onChange={(event) => type(event.target.value)} />
        )}
      </div>
      <div className="hint" id={`${id}-hint`}>
        {hint}
      </div>
      <div className="hint strong" id={`${id}-notice`} aria-live="polite">
        {notice ??
          (full ? `That is the limit of ${max} ${plural}. Remove one to add another.` : null)}
      </div>
    </div>
  )
}
