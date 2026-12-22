import { useId, useState, type FormEvent } from 'react'
import type { DigestSchedule, IntervalUnit, SearchConfig } from '@/api'
import {
  applyPreset,
  describeSchedule,
  MAX_EVERY,
  newSchedule,
  PRESET_LABELS,
  presetOf,
  WEEKDAYS,
  type Preset,
} from '@/utils/digest-schedule'

const UNITS: IntervalUnit[] = ['hour', 'day', 'week', 'month']

interface DigestFormProps {
  configs: SearchConfig[]
  /** Existing values when editing; a new daily digest otherwise. */
  initial?: { configId: string; schedule: DigestSchedule }
  /** Saved search picked at first in a new digest. */
  defaultConfigId?: string
  minHours: number
  submitLabel: string
  /** Rejects with the message to show. */
  onSubmit: (configId: string, schedule: DigestSchedule) => Promise<void>
  onCancel: () => void
}

/** Which saved search to email, and how often. */
export function DigestForm({
  configs,
  initial,
  defaultConfigId,
  minHours,
  submitLabel,
  onSubmit,
  onCancel,
}: DigestFormProps) {
  const id = useId()
  // A digest whose saved search was deleted has to pick another one.
  const [configId, setConfigId] = useState(() => {
    const wanted = initial?.configId ?? defaultConfigId
    return (configs.find((config) => config.id === wanted) ?? configs[0])?.id ?? ''
  })
  const [schedule, setSchedule] = useState<DigestSchedule>(
    () => initial?.schedule ?? newSchedule(),
  )
  const [preset, setPreset] = useState<Preset>(() => presetOf(schedule))
  const [every, setEvery] = useState(String(schedule.every))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const patch = (changes: Partial<DigestSchedule>) =>
    setSchedule((current) => ({ ...current, ...changes }))

  const { unit, weekdays } = schedule
  const custom = preset === 'custom'
  const min = unit === 'hour' ? minHours : 1
  const amount = custom ? Number(every) : schedule.every
  const problem =
    custom && !(Number.isInteger(amount) && amount >= min && amount <= MAX_EVERY[unit])
      ? `Enter a whole number from ${min} to ${MAX_EVERY[unit]}.`
      : unit === 'week' && weekdays.length === 0
        ? 'Pick at least one day.'
        : !schedule.time
          ? 'Pick a time.'
          : null

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (problem) return
    setBusy(true)
    setError(null)
    try {
      await onSubmit(configId, { ...schedule, every: amount })
    } catch (caught) {
      setError((caught as Error).message)
      setBusy(false)
    }
  }

  return (
    <form className="digest-form" onSubmit={submit}>
      <div className="field">
        <label htmlFor={`${id}-config`}>Saved search</label>
        <select
          id={`${id}-config`}
          value={configId}
          onChange={(event) => setConfigId(event.target.value)}
        >
          {configs.map((config) => (
            <option key={config.id} value={config.id}>
              {config.name}
            </option>
          ))}
        </select>
      </div>

      <div className="digest-when">
        <div className="field">
          <label htmlFor={`${id}-preset`}>How often</label>
          <select
            id={`${id}-preset`}
            value={preset}
            onChange={(event) => {
              const next = event.target.value as Preset
              setPreset(next)
              const changed = applyPreset(schedule, next)
              setSchedule(changed)
              setEvery(String(changed.every))
            }}
          >
            {Object.entries(PRESET_LABELS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-time`}>{unit === 'hour' ? 'Starting from' : 'Time'}</label>
          <input
            id={`${id}-time`}
            type="time"
            value={schedule.time}
            onChange={(event) => patch({ time: event.target.value.slice(0, 5) })}
          />
        </div>
      </div>

      {custom && (
        <div className="digest-when">
          <div className="field">
            <label htmlFor={`${id}-every`}>Every</label>
            <input
              id={`${id}-every`}
              type="number"
              inputMode="numeric"
              min={min}
              max={MAX_EVERY[unit]}
              value={every}
              onChange={(event) => setEvery(event.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor={`${id}-unit`}>Unit</label>
            <select
              id={`${id}-unit`}
              value={unit}
              onChange={(event) => {
                const next = event.target.value as IntervalUnit
                patch({ unit: next })
                if (next === 'hour' && Number(every) < minHours) setEvery(String(minHours))
              }}
            >
              {UNITS.map((option) => (
                <option key={option} value={option}>
                  {option}s
                </option>
              ))}
            </select>
          </div>
        </div>
      )}

      {unit === 'week' && preset !== 'weekdays' && (
        <fieldset className="digest-days">
          <legend className="lbl">On</legend>
          {WEEKDAYS.map((name, day) => {
            const on = weekdays.includes(day)
            return (
              <button
                key={name}
                type="button"
                className="chip"
                aria-pressed={on}
                aria-label={name}
                onClick={() =>
                  patch({
                    weekdays: on
                      ? weekdays.filter((other) => other !== day)
                      : [...weekdays, day].sort(),
                  })
                }
              >
                {name.slice(0, 3)}
              </button>
            )
          })}
        </fieldset>
      )}

      {unit === 'month' && (
        <div className="field">
          <label htmlFor={`${id}-day`}>Day of the month</label>
          <select
            id={`${id}-day`}
            value={schedule.day_of_month}
            onChange={(event) => patch({ day_of_month: Number(event.target.value) })}
          >
            {Array.from({ length: 31 }, (_, index) => (
              <option key={index + 1} value={index + 1}>
                {index + 1}
              </option>
            ))}
          </select>
          {schedule.day_of_month > 28 && (
            <p className="hint">Shorter months use their last day.</p>
          )}
        </div>
      )}

      <p className={problem ? 'hint err' : 'hint'} role="status">
        {problem ??
          `${describeSchedule({ ...schedule, every: amount })} (${schedule.timezone.replaceAll('_', ' ')} time)`}
      </p>
      {error && (
        <p role="alert" className="alert">
          {error}
        </p>
      )}
      <div className="digest-acts">
        <button type="submit" className="btn pri" disabled={busy || !!problem || !configId}>
          {submitLabel}
        </button>
        <button type="button" className="btn" onClick={onCancel} disabled={busy}>
          Cancel
        </button>
      </div>
    </form>
  )
}
