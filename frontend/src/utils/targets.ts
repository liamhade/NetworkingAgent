/** The companies and roles a search is limited to: limits, splitting typed text, wording. */

/** Mirrors the server's limits (`SearchRequest` in backend/src/schemas.py). */
export const MAX_COMPANIES = 10
export const MAX_COMPANY_LENGTH = 200
export const MAX_ROLES = 5
export const MAX_ROLE_LENGTH = 2000

/** Legal endings written after a comma, which belong to the name before it ("Acme, Inc."). */
const LEGAL_ENDINGS = [
  'inc', 'incorporated', 'llc', 'llp', 'lp', 'ltd', 'limited', 'corp', 'corporation', 'co', 'plc',
  'pbc', 'gmbh', 'ag', 'sa', 'nv', 'bv',
]

const letters = (text: string) => text.toLowerCase().replace(/[\s.]/g, '')

/** Text read so far from a token field: finished names, and what is still being typed. */
export interface Split {
  names: string[]
  rest: string
}

/** Every company name in `text`, separated by commas or line breaks. */
export function splitCompanies(text: string): string[] {
  return text.split(/[\r\n]+/).flatMap((line) => {
    const names: string[] = []
    for (const part of line.split(',').map((name) => name.trim())) {
      if (names.length > 0 && LEGAL_ENDINGS.includes(letters(part))) {
        names[names.length - 1] += `, ${part}`
      } else if (part) names.push(part)
    }
    return names
  })
}

/**
 * Split while typing. A name is finished by a comma, but "Acme," waits until the next letters
 * show whether "Inc." or another company follows.
 */
export function takeCompanies(text: string): Split {
  const comma = text.lastIndexOf(',')
  if (comma < 0) return { names: [], rest: text }
  const names = splitCompanies(text.slice(0, comma))
  const tail = text.slice(comma + 1)
  const last = names.at(-1)
  if (!last) return { names: [], rest: tail.trimStart() }
  if (!last.includes(',') && LEGAL_ENDINGS.some((ending) => ending.startsWith(letters(tail)))) {
    return { names: names.slice(0, -1), rest: last + text.slice(comma) }
  }
  return { names, rest: tail.trimStart() }
}

/** A role is whatever was typed or pasted: descriptions hold commas and line breaks. */
export function splitRoles(text: string): string[] {
  const role = text.trim()
  return role ? [role] : []
}

const listed = new Intl.ListFormat('en-US', { type: 'conjunction' })
const either = new Intl.ListFormat('en-US', { type: 'disjunction' })

const shorten = (text: string, limit = 60) => {
  const line = text.replace(/\s+/g, ' ').trim()
  return line.length <= limit ? line : `${line.slice(0, limit - 1).trimEnd()}…`
}

/** One sentence on what a search with these companies and roles returns. */
export function describeTargets(companies: string[] = [], roles: string[] = []): string {
  const at = listed.format(companies)
  const similar = `similar to ${either.format(roles.map((role) => `“${shorten(role)}”`))}`
  if (companies.length && roles.length) return `Returns only positions at ${at} that are ${similar}.`
  if (companies.length) return `Returns only open positions at ${at}, in any role.`
  if (roles.length) return `Returns only positions ${similar}, at any company.`
  return 'With both empty, the search covers any company and role that fits your profile.'
}
