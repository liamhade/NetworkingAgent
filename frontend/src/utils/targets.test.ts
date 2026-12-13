import { describe, expect, it } from 'vitest'
import { describeTargets, splitCompanies, splitRoles, takeCompanies } from '@/utils/targets'

describe('splitCompanies', () => {
  it.each([
    ['Ramp', ['Ramp']],
    ['Ramp, Datadog,', ['Ramp', 'Datadog']],
    ['Acme, Inc.', ['Acme, Inc.']],
    ['Acme, Inc., Beta, L.L.C., Ramp', ['Acme, Inc.', 'Beta, L.L.C.', 'Ramp']],
    ['Ramp\r\nAcme, Inc.\n\nNotion', ['Ramp', 'Acme, Inc.', 'Notion']],
    ['Inc.', ['Inc.']],
    [' , ', []],
  ])('%j', (text, names) => {
    expect(splitCompanies(text)).toEqual(names)
  })
})

describe('takeCompanies', () => {
  it.each([
    ['Ramp', [], 'Ramp'],
    ['Ramp,', [], 'Ramp,'], // "Inc." could still follow.
    ['Ramp, D', ['Ramp'], 'D'],
    ['Acme, In', [], 'Acme, In'],
    ['Acme, Inc.,', ['Acme, Inc.'], ''],
    ['Acme, Instacart', ['Acme'], 'Instacart'],
    [',', [], ''],
  ])('%j', (text, names, rest) => {
    expect(takeCompanies(text)).toEqual({ names, rest })
  })
})

describe('splitRoles', () => {
  it('keeps a description with commas and line breaks whole', () => {
    expect(splitRoles(' Own reporting, dashboards\nand SQL ')).toEqual([
      'Own reporting, dashboards\nand SQL',
    ])
    expect(splitRoles('  ')).toEqual([])
  })
})

describe('describeTargets', () => {
  it('says what each combination returns', () => {
    expect(describeTargets()).toMatch(/any company and role/)
    expect(describeTargets(['Ramp', 'Datadog'])).toBe(
      'Returns only open positions at Ramp and Datadog, in any role.',
    )
    expect(describeTargets([], ['Data Analyst', 'BI Analyst'])).toBe(
      'Returns only positions similar to “Data Analyst” or “BI Analyst”, at any company.',
    )
    expect(describeTargets(['Ramp'], ['x'.repeat(500)]).length).toBeLessThan(150)
  })
})
