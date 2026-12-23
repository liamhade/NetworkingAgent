import { describe, expect, it } from 'vitest'
import type { DigestSchedule } from '@/api'
import { applyPreset, describeSchedule, newSchedule, presetOf } from '@/utils/digest-schedule'

const make = (changes: Partial<DigestSchedule>): DigestSchedule => ({
  every: 1,
  unit: 'day',
  weekdays: [0],
  day_of_month: 1,
  time: '08:00',
  timezone: 'America/New_York',
  ...changes,
})

/** Some ICU versions put a narrow no-break space before AM/PM. */
const text = (changes: Partial<DigestSchedule>) =>
  describeSchedule(make(changes)).replace(/\u202f/g, ' ')

describe('describeSchedule', () => {
  it('reads like a sentence', () => {
    expect(text({})).toBe('Every day at 8:00 AM')
    expect(text({ unit: 'week', weekdays: [0, 1, 2, 3, 4] })).toBe('Every weekday at 8:00 AM')
    expect(text({ unit: 'week', every: 2, weekdays: [0, 3] })).toBe(
      'Every 2 weeks on Monday and Thursday at 8:00 AM',
    )
    expect(text({ unit: 'month', day_of_month: 22 })).toBe('Every month on the 22nd at 8:00 AM')
    expect(text({ unit: 'month', day_of_month: 11 })).toBe('Every month on the 11th at 8:00 AM')
    expect(text({ unit: 'hour', every: 12 })).toBe('Every 12 hours, counted from 8:00 AM')
  })
})

describe('presets', () => {
  const tuesday = new Date(2026, 11, 22)

  it('round-trip through a schedule', () => {
    for (const preset of ['daily', 'weekdays', 'weekly', 'monthly'] as const) {
      expect(presetOf(applyPreset(newSchedule(tuesday), preset, tuesday))).toBe(preset)
    }
    expect(presetOf(make({ every: 3 }))).toBe('custom')
  })

  it('weekly after weekdays goes back to a single day', () => {
    const weekdays = applyPreset(newSchedule(tuesday), 'weekdays', tuesday)
    expect(applyPreset(weekdays, 'weekly', tuesday).weekdays).toEqual([1])
  })
})
