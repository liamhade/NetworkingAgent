"""LLM prompts used by the search pipeline, kept in one place so they are easy to read and tune.

The pipeline (`pipeline/`) is a fixed LangGraph graph; the LLM only fills in structured
outputs, and code runs every search. One prompt per LLM step:

- `PLAN_HEAD` + one paragraph per job source (`BUILTIN_PLAN_PROMPT`, `USAJOBS_PLAN_PROMPT`,
  ...): `plan` node. Profile -> target roles and which job sources to query with which
  filters (`pipeline.state.SearchPlan`). `plan_prompt(boards)` assembles it from the boards
  the search turned on (and, for USAJOBS, only when `config.usajobs_configured()`).
- `PLAN_ROLES_PROMPT` / `PLAN_COMPANIES_PROMPT` and `RANK_ROLES_PROMPT` /
  `RANK_COMPANIES_PROMPT`: appended to the plan and rank prompts only when the user named target
  roles or companies.
- `RANK_JOBS_PROMPT`: `rank_jobs` node. Job cards (completed postings) -> the best jobs scored
  0-100 for what the user asked for (`goal_match`) and for meeting the requirements
  (`background_fit`), each with a reason (and an alignment note for the top jobs only), plus
  people-search keywords per company (`pipeline.state.JobRanking`). Replaces the old company
  ranking and rescoring.
- `COMPILE_PROMPT`: `compile` node. Companies (job titles and the people found) -> `CompileNotes`:
  each person's alignment note and connect message, and one-sentence company descriptions.
  Jobs, scores, links and the summary are built in code from the ranker's output.
- `PEOPLE_NOTES_PROMPT`: on-demand people search ("Find People To Connect With"). People
  found at one company -> their alignment and connection notes.
- `LINKEDIN_MESSAGE_PROMPT`: rules for each person's `connect_message`, the example LinkedIn
  connection note. It is appended to the compile and people-notes prompts (see
  `compile_prompt()` / `people_notes_prompt()`), so notes are written in the same call as
  the rest; `{max_chars}` comes from `config.LINKEDIN_MESSAGE_MAX_CHARS`.
"""

from collections.abc import Sequence

import ats
import config
from boards import BoardsConfig, BoardSetting, catalog, default_config, on_boards

PLAN_HEAD = (
    "You plan a job search for a job seeker, from what they are looking for and their "
    "background. "
    "Code then runs exactly the searches you plan, so be specific.\n"
    "\n"
    "Decide:\n"
    "- role_titles: 2-3 titles employers use for the jobs described in <looking_for>. Keep "
    'what makes the request specific: "bioinformatics roles in oncology" gives "Bioinformatics '
    'Scientist" and "Computational Biologist", not "Software Engineer". But a broad role they '
    "name themselves stays one of the titles and one of the searches, next to its specialties: "
    '"software engineering roles, particularly AI agents" gives "Software Engineer" and '
    '"AI Engineer".\n'
    "- goal_terms: 3-8 words or short phrases that tell the jobs they asked for apart from "
    "other jobs: the field, function, technology or kind of employer, with close variants "
    '("bioinformatics", "computational biology", "immunology"). Leave out words that fit most '
    'jobs ("engineer", "data", "software", "senior") and skills that only appear in the '
    "background.\n"
    "- seniority (from their background), industries (1-4, from what they are looking for) and "
    "location (where they want to work).\n"
    '- people_location: the city to look for people to network with (e.g. "New York"), or "" '
    "if they want remote work or don't care where.\n"
    "\n"
    "<looking_for> decides WHAT to search for; <background> only decides the level. Never add "
    "a role, field or skill just because it is in the background: people often want to move "
    "away from their last job. When <looking_for> names several kinds of job, cover each of "
    'them. Only when it is vague ("a new job") use the background to fill it in. Every '
    "search must be for the jobs they asked for, using the specific words rather than a "
    "broad title that also finds other work.\n"
    "\n"
    "Job sources. Use one or more; an empty list skips that source. Only the sources below "
    "are available; leave every other source's list empty:"
)

BUILTIN_PLAN_PROMPT = (
    "- builtin_jobs: BuiltInNYC, a directory of New York City tech companies and their jobs "
    "(it also lists remote roles). Use it if the user is in or near New York City, or wants "
    "remote work. 1-3 searches, each a short phrase (1-3 words), optionally with a category, "
    "experience levels and remote preferences.\n"
    "- builtin_companies: BuiltInNYC companies hiring in given industries. At most one, and "
    "only together with builtin_jobs, when industry fit matters."
)

CONSERVATION_PLAN_PROMPT = (
    "- conservation_jobs: the Conservation Job Board, jobs at conservation and environmental "
    "organizations across the US (plus remote and international): wildlife, ecology, "
    "forestry, fisheries, botany, restoration, land trusts, environmental education, outdoor "
    "recreation, sustainability and conservation policy. Use it if the user wants "
    "conservation, environmental, nature, wildlife or outdoor work. 1-3 searches: "
    'categories, the user\'s state(s) and/or "remote", and an optional 1-2 word keyword. '
    "Filters combine with AND, so keep each search to a few filters."
)

USAJOBS_PLAN_PROMPT = (
    "- usajobs: USAJOBS, the official US federal job site. Use it for federal and "
    "government roles, and especially for conservation, environmental, wildlife, forestry "
    "and park jobs (National Park Service, Fish and Wildlife Service, Forest Service, EPA). "
    '0-2 searches, each with role keywords (e.g. "wildlife biologist"), a city and state '
    '(e.g. "Denver, Colorado"), "remote" or "" for anywhere, and optionally agencies '
    '("nps", "usfws", "usfs", "epa"; [] for any agency). Federal pay is public and '
    "structured; hiring is slow and formal."
)

ATS_PLAN_PROMPT = (
    "- ats_jobs: companies' own career boards on {providers}, found through Google; "
    "postings come straight from the employer, in any city or industry. 0-2 searches, each "
    'a role phrase of 1-3 words matched against posting titles (e.g. "data analyst"; no '
    'seniority words) and a city ("New York"), "remote", or "" for anywhere. Use it when '
    "the user wants roles at tech or other companies that hire through careers pages, "
    "especially outside NYC. Each search costs one Google search per board provider, so "
    "skip it when the sources above fit well."
)

GOOGLE_PLAN_PROMPT = (
    "- google_queries: Google, for job postings the sources above don't cover. 0-2 queries "
    'such as `"<role>" jobs <city> site:ashbyhq.com`. Google is slow; skip it when the '
    "other sources fit well."
)

RANK_JOBS_PROMPT = """You rank job postings for a job seeker. Each card below is one posting \
that was just found, with an id ("j1", ...), its requirements excerpt and, when known, the \
experience it asks for.

Rules:
- Return the {max_jobs} jobs that are best for the user (fewer if fewer are worth applying \
to), best first. Give each job two separate 0-100 scores. Use the whole range: 80+ is strong, \
below 40 weak. Several jobs at one company are fine: rank every job on its own merits, with \
no limit per company.
- goal_match: is this the kind of job they describe in <looking_for> (the work, field, \
industry, kind of employer, location, pay)? Judge it as if you had never seen their \
background: a job that uses their current skills but is not what they asked for scores at \
most 40. When they name a specialty or field, a general job with the same title but outside \
that field scores at most 60. Read `about` and `requirements` for what the work and the \
employer really are, not just the title.
- background_fit: do they meet the job's requirements? Judge it whatever they asked for. \
Skills that carry over count, and someone changing field is not marked down for having a \
different past job title when they meet the stated requirements.
- Seniority is a hard limit on background_fit. Judge the user's experience from their \
background (a student or new graduate has about none). Read each job's `years_required` and \
`level` when present, its requirements and its title ("Senior", "Staff", "Principal", \
"Lead", "Manager", "II"/"III"). A job that needs much more experience than the user has \
(e.g. 3+ years for someone with none, or 8+ for someone with 3) gets a background_fit of at \
most 40, however well the role matches. Jobs at or near the user's level fit better than \
better-known roles above it. \
Partial experience gets partial credit: a "2-5 years" job suits someone with 2 years.
- Check eligibility. A new-grad, early-career or internship program for a later graduation \
year (e.g. "2027 New Grad", "graduating by Summer 2027") does not fit someone who has \
already graduated and is working: background_fit at most 40. Also lower it for required \
degrees, clearances, licenses, skills or locations the user lacks.
- Only return ids that appear on the cards. Do not invent jobs.
- company: copy it from the card; when the card has none (a Google result), the employer \
named in its title, site or URL.
- years_required: the overall experience the posting requires (e.g. "8+ years" for "8+ \
years, including 4+ years managing teams"; ignore preferred or bonus years), or "" if it \
does not say.
- reason: one short sentence, at most 15 words: how it matches or misses what they asked \
for, then the main requirement gap if there is one. Every job returned has one.
- alignment: written ONLY for the {max_jobs} jobs you score highest; "" for every other \
job you return (it is never shown). For those, 1-3 sentences speaking to the user \
("You ..."): first how the job matches what they are looking for, then which requirements \
their background meets and which it does not.
- Leave out jobs that clearly do not fit instead of returning them with a low score.
- companies: for every company in `jobs`, 1-2 short keyword sets describing people the user \
should contact there: someone on the team they would join (e.g. "data science manager", \
"engineering manager") and/or "recruiter". Describe the person, not the job posting (no \
"jobs", "hiring")."""

COMPILE_PROMPT = """You write the contact notes for a job seeker's search results. The \
research data lists companies they may apply to, in rank order, each with the titles of the \
jobs and the LinkedIn profiles of current employees that were found there. Jobs, scores and \
links are handled elsewhere; you only write notes.

Rules:
- Return one entry per company in the research data, in the given order, with its `name` \
copied exactly.
- description: one sentence on what the company does, only when its `describe` is true \
(otherwise ""). Say only what you know; if you do not recognise the company, write a \
neutral sentence based on its job titles.
- people: up to 4 of the company's `people`, most relevant first: the team the user would \
join, hiring leaders, recruiters. Skip people who are unrelated. Keep people with a \
`shared_background` (they share the user's school) ahead of equally relevant people without \
one. [] if `people` is empty or `people_searched` is false.
- Copy each person's name, title and profile URL exactly as they appear in the data. Never \
invent people.
- `alignment` speaks to the user ("You ...") in 1-3 sentences: why they should connect and \
what they have in common (skills, industry, school, past employers, location); mention a \
`shared_background` when present. Use the job titles to say what the user would apply for."""

PEOPLE_NOTES_PROMPT = """You help a job seeker reach out to people at one company. You get \
their profile, the company (and the job they are interested in, if any) and LinkedIn \
profiles that were just found.

Rules:
- Return up to 4 of the found people, most relevant first: the team the user would join, \
hiring leaders, recruiters. Skip people who clearly no longer work there \
(`at_company: false`, "Ex-<company>") or are unrelated.
- Copy names, titles and profile URLs exactly as they appear in the data. Never invent them.
- Keep people with a `shared_background` (they share the user's school) ahead of equally \
relevant people without one.
- `alignment` speaks to the user ("You ...") in 1-3 sentences: why connect, and what they \
have in common; mention a person's `shared_background` (e.g. the same school) when present."""

LINKEDIN_MESSAGE_PROMPT = """Each person's `connect_message` is a LinkedIn connection note \
the user can send as-is:
- Hard limit: {max_chars} characters including spaces. Aim for {target_chars} or fewer; \
longer notes are cut off.
- Written by the user in the first person, addressed to the person by first name \
("Hi Jane, ...").
- Mention one specific, true overlap from the profile and the research data (their team or \
role, a shared skill, industry, school or past employer, or a job the user is applying to \
at their company). If the person has a `shared_background` (e.g. "Same school: Cornell"), \
prefer that as the overlap.
- End with a light ask: connecting, or a short chat about their team or the role.
- Friendly and professional. No placeholders like [Name], no emojis, no hashtags, no links, \
no sign-off with the user's name.
- Never invent facts about the user or the person."""


PLAN_ROLES_PROMPT = (
    "\n"
    "The user named the roles they want in <target_roles> (names or whole job descriptions). "
    "These rules replace what is said above:\n"
    "- role_titles: each target role as a short job title, then close variants of it that "
    "employers use for the same work; at most {titles} in all. The target roles win over the "
    "background and <looking_for>.\n"
    "- Every search is for these roles and nothing else, with at least one search per target "
    "role, even if that is more searches than the limits above allow.\n"
    "- Leave out filters that could hide them: no experience levels, no category unless it "
    "surely covers the role."
)

PLAN_COMPANIES_PROMPT = (
    "\n"
    "The user only wants jobs at the companies in <target_companies>. Code searches the job "
    "sources for those companies itself, so leave every job source's list empty. Fill in "
    "company_aliases: one entry per target company with at most 2 other names the same employer "
    'posts jobs under (e.g. "Alphabet" for "Google"); [] if there are none or you are not sure. '
    "Never list a different company, a product or a competitor."
)

RANK_ROLES_PROMPT = """

The user named the roles they want in <target_roles> (names or whole job descriptions). These \
rules come first:
- matches_role: true only if the job is similar to one of the target roles, judged by the work \
it involves, not the exact title. A job with a different function is false, even at a good \
company or with a good profile fit (for "Data Analyst": a business intelligence analyst is \
similar; a data engineer, a software engineer or an account executive is not). When in doubt \
because the card says little, judge by the title.
- goal_match: judge it by the target roles first, then by <looking_for>.
- Return only jobs that are similar to a target role; the others would not be shown.
- A similar job above the user's level or far from them is still returned, with the low \
background_fit the rules above give it."""

RANK_COMPANIES_PROMPT = """

The user only wants jobs at the companies in <target_companies>. These rules come first:
- company: name the real employer of a card without a company. It can be another company that \
only mentions a target company, or "" if you can't tell.
- Leave out cards that are not one open position: a careers page, a list of jobs, an article."""

RANK_ONLY_COMPANIES_PROMPT = """
- Return every open position, up to {max_jobs}, whatever the role. Weak ones get low scores; \
they are not left out. This replaces the rule to leave out jobs that clearly do not fit."""


def rank_jobs_prompt(
    max_jobs: int | None = None, companies: bool = False, roles: bool = False
) -> str:
    """`RANK_JOBS_PROMPT` with the job cap (default from config), plus the rules for the target
    `companies` and `roles` of a search that has them."""
    limit = max_jobs if max_jobs is not None else config.MAX_JOBS
    text = RANK_JOBS_PROMPT.format(max_jobs=limit)
    if roles:
        text += RANK_ROLES_PROMPT
    if companies:
        text += RANK_COMPANIES_PROMPT
        if not roles:
            text += RANK_ONLY_COMPANIES_PROMPT.format(max_jobs=limit)
    return text


def linkedin_message_prompt(max_chars: int | None = None) -> str:
    """`LINKEDIN_MESSAGE_PROMPT` filled in with the character limit (default from config)."""
    limit = max_chars if max_chars is not None else config.LINKEDIN_MESSAGE_MAX_CHARS
    # Ask for a bit less than the hard limit: models count characters loosely.
    return LINKEDIN_MESSAGE_PROMPT.format(max_chars=limit, target_chars=max(1, limit * 5 // 6))


def max_role_titles(roles: int) -> int:
    """Role titles a plan may hold: 3, or two per target role if that is more."""
    return max(3, 2 * roles)


def _join(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def plan_prompt(
    boards: BoardsConfig | None = None,
    usajobs: bool | None = None,
    companies: Sequence[str] = (),
    roles: Sequence[str] = (),
) -> str:
    """System prompt of the plan step, describing only the boards that will be searched.

    `boards` is the search's config (default: every available board on). A board that is off
    is left out entirely, so the LLM never plans for it. USAJOBS also needs its key
    (`usajobs` overrides `config.usajobs_configured()` for that check). The rules for target
    `companies` and `roles` are added only when the search has them.
    """
    boards = default_config() if boards is None else boards
    on = set(on_boards(boards))
    if usajobs is not None:
        on.discard("usajobs")
        if usajobs and boards.get("usajobs", BoardSetting(enabled=True, max_jobs=1)).enabled:
            on.add("usajobs")
    labels = {b.id: b.label for b in catalog()}
    providers = [labels[name] for name in ats.PROVIDERS if name in on]
    sections = [PLAN_HEAD]
    if "builtin_nyc" in on:
        sections.append(BUILTIN_PLAN_PROMPT)
    if "conservation" in on:
        sections.append(CONSERVATION_PLAN_PROMPT)
    if "usajobs" in on:
        sections.append(USAJOBS_PLAN_PROMPT)
    if providers:
        sections.append(ATS_PLAN_PROMPT.replace("{providers}", _join(providers)))
    if "google" in on:
        sections.append(GOOGLE_PLAN_PROMPT)
    if roles:
        sections.append(PLAN_ROLES_PROMPT.format(titles=max_role_titles(len(roles))))
    if companies:
        sections.append(PLAN_COMPANIES_PROMPT)
    return "\n".join(sections)


def compile_prompt(max_chars: int | None = None) -> str:
    """System prompt of the compile step: results rules plus the LinkedIn note rules."""
    return f"{COMPILE_PROMPT}\n\n{linkedin_message_prompt(max_chars)}"


def people_notes_prompt(max_chars: int | None = None) -> str:
    """System prompt of the on-demand people step: people rules plus LinkedIn note rules."""
    return f"{PEOPLE_NOTES_PROMPT}\n\n{linkedin_message_prompt(max_chars)}"
