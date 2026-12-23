import type { DigestSchedule, IntervalUnit } from '@/api'

export const WEEKDAYS = [
  'Monday',
  'Tuesday',
  'Wednesday',
  'Thursday',
  'Friday',
  'Saturday',
  'Sunday',
] as const

export type Preset = 'daily' | 'weekdays' | 'weekly' | 'monthly' | 'custom'

export const PRESET_LABELS: Record<Preset, string> = {
  daily: 'Every day',
  weekdays: 'Every weekday (Mon to Fri)',
  weekly: 'Every week',
  monthly: 'Every month',
  custom: 'Custom interval…',
}

/** Mirrors the server's limits (`digests/models.py`). */
export const MAX_EVERY: Record<IntervalUnit, number> = { hour: 168, day: 365, week: 52, month: 12 }

const WORK_WEEK = [0, 1, 2, 3, 4]
const isWorkWeek = (days: number[]) => days.join() === WORK_WEEK.join()

export const newSchedule = (now = new Date()): DigestSchedule => ({
  every: 1,
  unit: 'day',
  weekdays: [(now.getDay() + 6) % 7],
  day_of_month: now.getDate(),
  time: '08:00',
  timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
})

/** The frequency option a schedule matches. */
export function presetOf({ every, unit, weekdays }: DigestSchedule): Preset {
  if (every !== 1 || unit === 'hour') return 'custom'
  if (unit === 'day') return 'daily'
  if (unit === 'month') return 'monthly'
  return isWorkWeek(weekdays) ? 'weekdays' : 'weekly'
}

/** `schedule` changed to a frequency option, keeping its time and time zone. */
export function applyPreset(
  schedule: DigestSchedule,
  preset: Preset,
  now = new Date(),
): DigestSchedule {
  if (preset === 'daily') return { ...schedule, every: 1, unit: 'day' }
  if (preset === 'monthly') return { ...schedule, every: 1, unit: 'month' }
  if (preset === 'weekdays') return { ...schedule, every: 1, unit: 'week', weekdays: WORK_WEEK }
  if (preset === 'weekly') {
    const weekdays = isWorkWeek(schedule.weekdays) ? [(now.getDay() + 6) % 7] : schedule.weekdays
    return { ...schedule, every: 1, unit: 'week', weekdays }
  }
  return schedule
}

const listFormat = new Intl.ListFormat('en', { type: 'conjunction' })

/** "08:00" as "8:00 AM", in the reader's own format. */
export function formatTime(time: string): string {
  const [hours, minutes] = time.split(':').map(Number)
  return new Date(2000, 0, 1, hours, minutes).toLocaleTimeString(undefined, {
    hour: 'numeric',
    minute: '2-digit',
  })
}

function ordinal(day: number): string {
  const suffix = { one: 'st', two: 'nd', few: 'rd' } as Record<string, string>
  return `${day}${suffix[new Intl.PluralRules('en', { type: 'ordinal' }).select(day)] ?? 'th'}`
}

/** "Every 2 weeks on Monday and Thursday at 8:00 AM". */
export function describeSchedule(schedule: DigestSchedule): string {
  const { every, unit, weekdays, day_of_month } = schedule
  const time = formatTime(schedule.time)
  if (unit === 'hour') return `Every ${every} hours, counted from ${time}`
  if (unit === 'week' && every === 1 && isWorkWeek(weekdays)) return `Every weekday at ${time}`
  const interval = every === 1 ? `Every ${unit}` : `Every ${every} ${unit}s`
  if (unit === 'week') {
    return `${interval} on ${listFormat.format(weekdays.map((day) => WEEKDAYS[day]))} at ${time}`
  }
  if (unit === 'month') return `${interval} on the ${ordinal(day_of_month)} at ${time}`
  return `${interval} at ${time}`
}
