/** Client for the FastAPI backend (see backend/src/server.py and schemas.py). */

/** One board in a search: on or off, and the most jobs to gather from it. */
export interface BoardSetting {
  enabled: boolean
  max_jobs: number
}

/** `{board_id: setting}`: the self-contained boards config a search carries. */
export type BoardsConfig = Record<string, BoardSetting>

/** A job board as `GET /api/search/boards` describes it (the single source of truth). */
export interface BoardInfo {
  id: string
  label: string
  description: string
  /** False when the board can't run right now (e.g. USAJOBS without an API key). */
  available: boolean
  unavailable_reason: string
  default: BoardSetting
  min_jobs: number
  max_jobs: number
}

export interface SearchRequest {
  background: string
  location: string
  looking_for: string
  /** Schools attended, most relevant first; used to find people with the same school. */
  education?: string[]
  /** Only return jobs at these companies; empty or absent for any company. */
  companies?: string[]
  /** Only return jobs similar to these role names or descriptions; empty for any role. */
  roles?: string[]
  /** Boards to search; leave out for the server's defaults (older searches have none). */
  boards?: BoardsConfig
}

export type ResumeProfile = Pick<
  SearchRequest,
  'background' | 'location' | 'looking_for' | 'education'
>

/**
 * The search parameters as saved for the user (`GET`/`PUT /api/search/params`): a
 * `SearchRequest` whose text fields may be empty (a draft). Boards come back normalized.
 */
export type SearchParams = SearchRequest

/** The user's saved resume (`GET /api/resume/saved`); the PDF itself is at `savedResumeUrl`. */
export interface SavedResume {
  filename: string
  /** Bytes of the original PDF. */
  size: number
  /** Bytes stored after compression. */
  stored_size: number
  /** ISO-8601 UTC timestamp. */
  uploaded_at: string
  profile: ResumeProfile
}

export interface JobResult {
  title: string
  url: string
  location: string
  salary: string
  alignment: string
  /** Fit with the user's profile, 0-100 (server-computed); absent on older searches. */
  score?: number | null
  /** Position in the ranker's list, 1 = best; absent on searches saved before ranking jobs. */
  rank?: number | null
  /** Experience the posting asks for, e.g. "3+ years". */
  years_required?: string | null
  /** At most two other hard requirements, e.g. "Bachelor's or equiv.", "TS/SCI clearance". */
  requirements?: string[]
  /** The ranker's one-sentence reason for the score. */
  reason?: string | null
  /** Stable identity across searches (server-computed); keys the APPLIED toggle. */
  key: string
}

export interface PersonResult {
  name: string
  title: string
  profile_url: string
  alignment: string
  /** Example LinkedIn connection note (server caps its length); absent on older searches. */
  connect_message?: string
  /** What you share with them, e.g. "Same school: Cornell"; absent when nothing was found. */
  shared_background?: string
  /** Stable identity across searches (server-computed); keys the CONNECTED toggle. */
  key: string
}

export interface CompanyResult {
  name: string
  url: string
  description: string
  alignment: string
  jobs: JobResult[]
  people: PersonResult[]
  /** Fit with the user's profile, 0-100; results come sorted by it. Absent on older searches. */
  score?: number | null
  /**
   * True once a people search ran for this company, so an empty `people` means "no one
   * found" rather than "not searched yet". Only the top companies are searched during a
   * search; the rest on demand (`findPeople`).
   */
  people_searched?: boolean
  /** Stable identity across searches (server-computed); keys the pin. Absent if unkeyed. */
  key?: string
}

export interface SearchResults {
  summary: string
  companies: CompanyResult[]
}

export type AgentEvent =
  | { type: 'status'; message: string }
  | { type: 'result'; data: SearchResults }
  | { type: 'error'; message: string }
  | { type: 'saved'; search: SearchSummary }
  /** The search was cancelled; the last event of its stream. */
  | { type: 'cancelled'; search: SearchSummary }
  /** First event of a search stream: the saved (still running) search, so its id is known. */
  | { type: 'started'; search: SearchSummary }

/** Fired on `window` when the API says the session is gone (401), so the app can sign in again. */
export const UNAUTHORIZED_EVENT = 'na:unauthorized'

/** Fired on `window` when a signed-in user turns out not to be approved (403 with `access`). */
export const NO_ACCESS_EVENT = 'na:no-access'

/** True for the 403 the server answers an unapproved account (not the admin page's 403). */
export async function isNoAccess(response: Response): Promise<boolean> {
  if (response.status !== 403) return false
  try {
    return typeof (await response.clone().json()).access === 'string'
  } catch {
    return false
  }
}

/** `fetch` for `/api` calls: a 401 (outside `/api/auth`) means "signed out". */
async function apiFetch(input: string, init?: RequestInit): Promise<Response> {
  const response = await fetch(input, init)
  if (response.status === 401 && !input.startsWith('/api/auth/')) {
    window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))
  } else if (await isNoAccess(response)) {
    window.dispatchEvent(new Event(NO_ACCESS_EVENT))
  }
  return response
}

async function errorMessage(response: Response): Promise<string> {
  try {
    const body = await response.json()
    if (typeof body.detail === 'string') return body.detail
  } catch {
    // Not JSON; fall through.
  }
  return `Request failed (${response.status})`
}

export async function parseResume(file: File): Promise<ResumeProfile> {
  const form = new FormData()
  form.append('file', file)
  const response = await apiFetch('/api/resume', { method: 'POST', body: form })
  if (!response.ok) throw new Error(await errorMessage(response))
  return response.json()
}

/** Download link for the saved resume PDF. */
export const savedResumeUrl = '/api/resume/saved/file'

/** The saved resume, or null when none was uploaded yet. */
export const getSavedResume = (signal?: AbortSignal) =>
  getJson<SavedResume | null>('/api/resume/saved', signal)

export async function deleteSavedResume(): Promise<void> {
  const response = await apiFetch('/api/resume/saved', { method: 'DELETE' })
  if (!response.ok) throw new Error(await errorMessage(response))
}

/** The last saved search parameters, or null when none were saved yet. */
export const getSearchParams = (signal?: AbortSignal) =>
  getJson<SearchParams | null>('/api/search/params', signal)

export async function saveSearchParams(params: SearchParams): Promise<SearchParams> {
  const response = await apiFetch('/api/search/params', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(params),
  })
  if (!response.ok) throw new Error(await errorMessage(response))
  return response.json()
}

/** A named, saved search configuration (`/api/search/configs`); `params` is a `SearchParams`. */
export interface SearchConfig {
  id: string
  name: string
  params: SearchParams
  /** ISO-8601 UTC timestamps. */
  created_at: string
  updated_at: string
}

export const listSearchConfigs = (signal?: AbortSignal) =>
  getJson<SearchConfig[]>('/api/search/configs', signal)

async function sendJson<T>(url: string, method: string, body: unknown): Promise<T> {
  const response = await apiFetch(url, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (!response.ok) throw new Error(await errorMessage(response))
  return response.json()
}

/** Save `params`; without a name the server picks "Search Configuration #n". */
export const createSearchConfig = (params: SearchParams, name?: string) =>
  sendJson<SearchConfig>(
    '/api/search/configs',
    'POST',
    name === undefined ? { params } : { params, name },
  )

/** Rename a configuration and/or overwrite its parameters. */
export const updateSearchConfig = (id: string, changes: { name?: string; params?: SearchParams }) =>
  sendJson<SearchConfig>(`/api/search/configs/${encodeURIComponent(id)}`, 'PATCH', changes)

export async function deleteSearchConfig(id: string): Promise<void> {
  const response = await apiFetch(`/api/search/configs/${encodeURIComponent(id)}`, {
    method: 'DELETE',
  })
  if (!response.ok) throw new Error(await errorMessage(response))
}

/** Read a Server-Sent Events response, calling `onEvent` for every event in it. */
async function readEvents(
  response: Response,
  onEvent: (event: AgentEvent) => void,
): Promise<void> {
  if (!response.ok || !response.body) throw new Error(await errorMessage(response))

  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += value
    const chunks = buffer.split('\n\n')
    buffer = chunks.pop() ?? ''
    for (const chunk of chunks) {
      const data = chunk
        .split('\n')
        .filter((line) => line.startsWith('data:'))
        .map((line) => line.slice(5).trimStart())
        .join('\n')
      if (data) onEvent(JSON.parse(data) as AgentEvent)
    }
  }
}

/**
 * Start a search and call `onEvent` for every Server-Sent Event it streams back. The search
 * runs on the server regardless of this stream: closing or aborting it does not stop it
 * (follow it again with `streamSearchEvents`).
 */
export async function streamSearch(
  request: SearchRequest,
  onEvent: (event: AgentEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const response = await apiFetch('/api/search', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
    signal,
  })
  await readEvents(response, onEvent)
}

/**
 * Follow a search that is already running (or finished) from its first progress message,
 * until it ends.
 */
export async function streamSearchEvents(
  id: string,
  onEvent: (event: AgentEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const response = await apiFetch(`/api/searches/${encodeURIComponent(id)}/events`, { signal })
  await readEvents(response, onEvent)
}

export interface User {
  id: string
  display_name: string
  created_at: string
  /** The owner (`OWNER_EMAIL`): sees the Admin tab. */
  is_admin?: boolean
}

/** `running`: still searching in the background; `error`: failed or interrupted. */
export type SearchStatus = 'running' | 'done' | 'error' | 'cancelled'

/** One entry in the search-history side panel. */
export interface SearchSummary {
  id: string
  title: string
  /** ISO-8601 UTC timestamp. */
  created_at: string
  status: SearchStatus
}

export interface SavedSearch extends SearchSummary {
  user_id: string
  request: SearchRequest
  /** Empty until the search is done. */
  results: SearchResults
  /** Progress messages so far. */
  messages: string[]
  /** Why the search failed (status `error`). */
  error: string | null
}

/** Cancel a running search (the server refuses with 409 if it already ended). */
export async function cancelSearch(id: string): Promise<SearchSummary> {
  const response = await apiFetch(`/api/searches/${encodeURIComponent(id)}/cancel`, {
    method: 'POST',
  })
  if (!response.ok) throw new Error(await errorMessage(response))
  return response.json()
}

/**
 * Delete a saved search (the server refuses with 409 while it is running, 404 if unknown).
 * Its companies, jobs and people leave the entity pages; applied/connected marks and pins stay.
 */
export async function deleteSearch(id: string): Promise<void> {
  const response = await apiFetch(`/api/searches/${encodeURIComponent(id)}`, { method: 'DELETE' })
  if (!response.ok) throw new Error(await errorMessage(response))
}

async function getJson<T>(url: string, signal?: AbortSignal): Promise<T> {
  const response = await apiFetch(url, { signal })
  if (!response.ok) throw new Error(await errorMessage(response))
  return response.json()
}

export const getCurrentUser = (signal?: AbortSignal) => getJson<User>('/api/me', signal)

export const getSearchBoards = (signal?: AbortSignal) =>
  getJson<BoardInfo[]>('/api/search/boards', signal)

export const listSearches = (signal?: AbortSignal) =>
  getJson<SearchSummary[]>('/api/searches', signal)

/**
 * Find people to connect with at one company of a saved search, optionally for one of its
 * jobs. The server saves them into the search and returns the updated company. Several
 * calls can run at once.
 */
export async function findPeople(
  searchId: string,
  companyKey: string,
  jobKey?: string,
  /** Only people from the user's school (the people pane's checkbox). */
  sameSchool = false,
): Promise<CompanyResult> {
  const response = await apiFetch(`/api/searches/${encodeURIComponent(searchId)}/people`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      company_key: companyKey,
      job_key: jobKey ?? null,
      same_school: sameSchool,
    }),
  })
  if (!response.ok) throw new Error(await errorMessage(response))
  return response.json()
}

export const getSearch =(id: string, signal?: AbortSignal) =>
  getJson<SavedSearch>(`/api/searches/${encodeURIComponent(id)}`, signal)

/** Entities with a toggle: jobs (APPLIED) and people (CONNECTED). */
export type StatusKind = 'job' | 'person'

/** `{kind: {entityKey: active}}`; a missing key means NOT APPLIED / NOT CONNECTED. */
export type StatusMap = Record<StatusKind, Record<string, boolean>>

export const getStatuses = (signal?: AbortSignal) => getJson<StatusMap>('/api/statuses', signal)

export async function setStatus(kind: StatusKind, key: string, active: boolean): Promise<void> {
  const response = await apiFetch('/api/statuses', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ kind, key, active }),
  })
  if (!response.ok) throw new Error(await errorMessage(response))
}

/** Entities that can be pinned to come back to later. */
export type PinKind = 'company' | 'job' | 'person'

/** `{kind: {entityKey: pinned}}`; a missing key means not pinned. */
export type PinMap = Record<PinKind, Record<string, boolean>>

export const getPins = (signal?: AbortSignal) => getJson<PinMap>('/api/pins', signal)

export async function setPin(kind: PinKind, key: string, pinned: boolean): Promise<void> {
  const response = await apiFetch('/api/pins', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ kind, key, pinned }),
  })
  if (!response.ok) throw new Error(await errorMessage(response))
}

/** Where and when an entity was seen across the user's searches. */
export interface Sighting {
  /** Entity key; matches `key` in search results (and the status / pin maps). */
  key: string
  /** ISO-8601 UTC timestamps of the oldest / newest search it appeared in. */
  first_seen: string
  last_seen: string
  /** Searches it appeared in, most recent first. */
  searches: SearchSummary[]
}

export interface CompanyEntity extends Sighting {
  name: string
  url: string
  description: string
  alignment: string
  job_count: number
  person_count: number
}

export interface JobEntity extends Sighting {
  title: string
  url: string
  location: string
  salary: string
  alignment: string
  company: string
  company_key: string
}

export interface PersonEntity extends Sighting {
  name: string
  title: string
  profile_url: string
  alignment: string
  /** Example LinkedIn connection note (server caps its length); absent on older searches. */
  connect_message?: string
  shared_background?: string
  company: string
  company_key: string
}

export interface EntityMap {
  companies: CompanyEntity
  jobs: JobEntity
  people: PersonEntity
}

export type EntityKind = keyof EntityMap

/** Everything of one kind seen across the user's searches, most recently seen first. */
export const listEntities = <K extends EntityKind>(kind: K, signal?: AbortSignal) =>
  getJson<EntityMap[K][]>(`/api/entities/${kind}`, signal)

export interface AuthConfig {
  /** False in development: everyone is TEST_USER and there is nothing to sign in to. */
  enabled: boolean
  /** `LOCAL_DEV_MODE`: any credentials sign in as TEST_USER. */
  local_dev?: boolean
  /** Where "Continue with Google" goes; empty or absent when it isn't set up. */
  google_url?: string
}

export const getAuthConfig = (signal?: AbortSignal) => getJson<AuthConfig>('/api/auth/config', signal)

async function postAuth(url: string, body: unknown): Promise<void> {
  const response = await apiFetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (!response.ok) throw new Error(await errorMessage(response))
}

/** Sets the session cookies, whether or not the account is approved yet. */
export const signIn = (email: string, password: string) =>
  postAuth('/api/auth/login', { email, password })

/** Create an account and sign in. It doesn't request access. */
export const signUp = (email: string, password: string) =>
  postAuth('/api/auth/signup', { email, password })

/** Where the signed-in account stands (`GET /api/access`). */
export interface AccessState {
  status: 'none' | 'pending' | 'approved' | 'denied'
  email: string
  /** The owner was emailed about this request. */
  emailed: boolean
  /** ISO time until which no further email is sent; null if one may be sent now. */
  resend_at: string | null
  /** Why the email just asked for didn't go. */
  problem: string
}

export const getAccess = (signal?: AbortSignal) => getJson<AccessState>('/api/access', signal)

/** Ask the owner for access, or remind them. */
export const requestAccess = () => sendJson<AccessState>('/api/access/request', 'POST', {})

export async function signOut(): Promise<void> {
  await apiFetch('/api/auth/logout', { method: 'POST' })
}

export type WhitelistStatus = 'pending' | 'approved' | 'denied'

export interface AdminUsage {
  calls: number
  total_tokens: number
  cost_usd: number
  /** ISO time of the latest LLM call; empty if none. */
  last_used_at: string
}

export interface AdminUser {
  /** The account email, or the user id when no email is known (e.g. TEST_USER). */
  email: string
  /** null: an account that never asked for access. */
  status: WhitelistStatus | null
  is_owner: boolean
  user_id: string
  requested_at: string | null
  decided_at: string | null
  joined_at: string | null
  /** Google confirmed the account holder owns the address. */
  google_verified?: boolean
  usage: AdminUsage
}

export interface AdminOverview {
  owner_email: string
  users: AdminUser[]
  totals: AdminUsage
}

export const getAdminOverview = (signal?: AbortSignal) =>
  getJson<AdminOverview>('/api/admin/users', signal)

/** Put an email on the whitelist (approve a request, or pre-approve). */
export const addToWhitelist = (email: string) =>
  sendJson<{ email: string; status: WhitelistStatus }>('/api/admin/whitelist', 'PUT', { email })

/** Take an email off the whitelist (or turn down its request). Blocked at once. */
export async function removeFromWhitelist(email: string): Promise<void> {
  const response = await apiFetch(`/api/admin/whitelist/${encodeURIComponent(email)}`, {
    method: 'DELETE',
  })
  if (!response.ok) throw new Error(await errorMessage(response))
}

/** Give an account a new temporary password (owner only); shown once, no email is sent. */
export const resetUserPassword = (email: string) =>
  sendJson<{ email: string; password: string }>(
    `/api/admin/users/${encodeURIComponent(email)}/reset-password`,
    'POST',
    {},
  )

/** The signed-in user changes their own password. */
export async function changePassword(currentPassword: string, newPassword: string): Promise<void> {
  const response = await apiFetch('/api/account/password', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
  })
  if (!response.ok) throw new Error(await errorMessage(response))
}

export type IntervalUnit = 'hour' | 'day' | 'week' | 'month'

/** "Every `every` `unit`s at `time`", in `timezone`. */
export interface DigestSchedule {
  every: number
  unit: IntervalUnit
  /** 0 = Monday; used when `unit` is `week`. */
  weekdays: number[]
  /** Used when `unit` is `month`; shorter months use their last day. */
  day_of_month: number
  /** `HH:MM`, 24-hour. */
  time: string
  /** IANA name, e.g. "America/New_York". */
  timezone: string
}

/** A saved search that runs on a schedule and emails what is new. */
export interface Digest {
  id: string
  config_id: string
  /** null: the saved search was deleted. */
  config_name: string | null
  schedule: DigestSchedule
  enabled: boolean
  running: boolean
  next_run_at: string
  last_run: {
    at: string
    status: 'sent' | 'nothing_new' | 'failed' | 'cancelled'
    detail: string
    jobs: number
    people: number
  } | null
}

export interface DigestList {
  /** False when emails can't be sent; `reason` says why. */
  available: boolean
  reason: string
  /** Where the digests go: always the account's own address. */
  email: string
  /** Shortest hourly interval allowed. */
  min_hours: number
  digests: Digest[]
}

export const listDigests = (signal?: AbortSignal) => getJson<DigestList>('/api/digests', signal)

export const createDigest = (config_id: string, schedule: DigestSchedule) =>
  sendJson<Digest>('/api/digests', 'POST', { config_id, schedule })

/** Change the saved search or schedule, or pause / resume (`enabled`). */
export const updateDigest = (
  id: string,
  changes: { config_id?: string; schedule?: DigestSchedule; enabled?: boolean },
) => sendJson<Digest>(`/api/digests/${encodeURIComponent(id)}`, 'PATCH', changes)

/** Search and send now, without changing the schedule. */
export const runDigest = (id: string) =>
  sendJson<Digest>(`/api/digests/${encodeURIComponent(id)}/run`, 'POST', {})

export async function deleteDigest(id: string): Promise<void> {
  const response = await apiFetch(`/api/digests/${encodeURIComponent(id)}`, { method: 'DELETE' })
  if (!response.ok) throw new Error(await errorMessage(response))
}

/** One person's looked-up work email (Apollo); "not found" is remembered too. */
export interface EmailResult {
  status: 'found' | 'not_found'
  email: string
  /** Apollo's status, e.g. `verified` or `extrapolated`; may be empty. */
  email_status: string
  looked_up_at: string
}

export const getEmails = (signal?: AbortSignal) =>
  getJson<{ available: boolean; results: Record<string, EmailResult> }>('/api/emails', signal)

/** Find one saved person's work email. Can spend one of the owner's Apollo credits. */
export const lookupEmail = (key: string) =>
  sendJson<EmailResult>('/api/emails/lookup', 'POST', { key })
