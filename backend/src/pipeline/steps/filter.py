"""The `filter` node: cheap code-only cuts before any posting is read or ranked.

Drops duplicates, jobs far from the user and jobs that ask for far more experience than the
user has; keeps the `config.RANK_MAX_JOBS` closest to what the user asked for (the plan's
`goal_terms`, then its role titles, then the most recent); then completes
those with `complete_jobs` (boards such as builtinnyc.com answer a burst of reads with HTTP
429, so only jobs that survive are read) and drops, again, jobs whose real requirements turn
out to be far above the user's level. Every cut is conservative: a job with an unknown
location or experience is kept, and so is every remote job.

When the user named companies or roles, experience (and, with companies, location) only orders
the jobs, and a job whose posting turns out to be another company's is dropped.
"""

import re

import config
from entities.keys import normalize_text
from pipeline.state import Job, JobPosting, PipelineState
from pipeline.steps.background import user_years
from pipeline.steps.common import name_key, plural, status, url_key
from pipeline.steps.complete import complete_jobs
from pipeline.targets import Targets, nothing_found, title_matches
from schemas import SearchRequest, SearchResults, TraceStep

FAR_YEARS = 4
"""A job is dropped when it asks for at least this many years more than the user has."""

_STATE = re.compile(r",\s*([A-Z]{2})\b")
_WORD = re.compile(r"[a-z]{2,}")
_TERM = re.compile(r"[a-z0-9+#]+")
_GENERIC = {
    "remote", "hybrid", "onsite", "site", "office", "in", "on", "or", "and", "the", "of", "area",
    "metro", "greater", "united", "states", "usa", "us", "anywhere", "nationwide", "north",
    "america", "city", "county", "flexible", "multiple", "locations", "location",
}  # fmt: skip
_STATES = {
    "alabama": "al", "alaska": "ak", "arizona": "az", "arkansas": "ar", "california": "ca",
    "colorado": "co", "connecticut": "ct", "delaware": "de", "florida": "fl", "georgia": "ga",
    "hawaii": "hi", "idaho": "id", "illinois": "il", "indiana": "in", "iowa": "ia",
    "kansas": "ks", "kentucky": "ky", "louisiana": "la", "maine": "me", "maryland": "md",
    "massachusetts": "ma", "michigan": "mi", "minnesota": "mn", "mississippi": "ms",
    "missouri": "mo", "montana": "mt", "nebraska": "ne", "nevada": "nv", "new hampshire": "nh",
    "new jersey": "nj", "new mexico": "nm", "new york": "ny", "north carolina": "nc",
    "north dakota": "nd", "ohio": "oh", "oklahoma": "ok", "oregon": "or", "pennsylvania": "pa",
    "rhode island": "ri", "south carolina": "sc", "south dakota": "sd", "tennessee": "tn",
    "texas": "tx", "utah": "ut", "vermont": "vt", "virginia": "va", "washington": "wa",
    "west virginia": "wv", "wisconsin": "wi", "wyoming": "wy",
}  # fmt: skip
_NYC_AREA = {"nyc", "ny", "nj", "brooklyn", "manhattan", "queens", "bronx", "hoboken", "jersey"}


def _places(text: str) -> set[str]:
    """Place tokens of a location: state codes (names and ", NY" forms), cities, NYC aliases."""
    lowered = text.lower()
    tokens = {t.lower() for t in _STATE.findall(text)}
    for name, code in _STATES.items():
        if name in lowered:
            tokens.add(code)
    tokens |= {w for w in _WORD.findall(lowered) if w not in _GENERIC}
    if tokens & _NYC_AREA or "new york" in lowered:
        tokens |= _NYC_AREA | {"ny"}
    return tokens


def far_from(user_location: str, job_location: str) -> bool:
    """True only when `job_location` names a place and shares nothing with the user's."""
    if not job_location.strip() or "remote" in job_location.lower():
        return False
    if not user_location.strip() or "remote" in user_location.lower():
        return False
    job, user = _places(job_location), _places(user_location)
    return bool(job) and bool(user) and not (job & user)


def min_years(label: str) -> int | None:
    """The first number of "3+ years" / "2-4 years", or None."""
    match = re.search(r"\d+", label)
    return int(match.group()) if match else None


def too_senior(job: Job, years: int | None) -> bool:
    required = min_years(job.years_required) if years is not None else None
    return required is not None and years is not None and required - years >= FAR_YEARS


def dedupe(jobs: list[Job]) -> list[Job]:
    """First of each URL, and of each company + title + location (the same job on two boards)."""
    seen_urls: set[str] = set()
    seen_titles: set[tuple[str, str, str]] = set()
    kept = []
    for job in jobs:
        url = url_key(job.url)
        title = (name_key(job.company), normalize_text(job.title), normalize_text(job.location))
        if url in seen_urls or (title[0] and title in seen_titles):
            continue
        seen_urls.add(url)
        seen_titles.add(title)
        kept.append(job)
    return kept


_COMMON_TITLE_WORDS = {
    "analyst", "associate", "data", "developer", "engineer", "engineering", "junior", "lead",
    "manager", "officer", "scientist", "senior", "software", "specialist", "staff",
}  # fmt: skip
"""Title words shared by unrelated jobs: alone they don't show that a job is what was asked."""


def _stem(word: str) -> str:
    """Crude stem, matched as a prefix: "agents" -> "agent", "immunology" -> "immunolog"
    (also "immunological"), "engineering" -> "engineer"."""
    if len(word) > 6 and word.endswith("ing"):
        return word[:-3]
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word[:-1] if len(word) > 6 and word.endswith("y") else word


def _has(stem: str, words: list[str]) -> bool:
    # Short words must match whole ("ai" is not the start of "aid"), plurals aside.
    return any(
        w == stem or w == stem + "s" or (len(stem) > 3 and w.startswith(stem)) for w in words
    )


def goal_hits(job: Job, goal_terms: list[str]) -> int:
    """How strongly the listing shows what the user asked for: 2 for every goal term in the
    title, 1 for one in the company, summary or level. Terms made only of common title words
    are ignored."""
    title = _TERM.findall(job.title.lower())
    rest = _TERM.findall(f"{job.company} {job.summary} {job.level}".lower())
    hits = 0
    for term in dict.fromkeys(t.lower() for t in goal_terms):
        words = _TERM.findall(term)
        if not words or set(words) <= _COMMON_TITLE_WORDS:
            continue
        stems = [_stem(w) for w in words]
        if all(_has(s, title) for s in stems):
            hits += 2
        elif all(_has(s, title + rest) for s in stems):
            hits += 1
    return hits


def order_jobs(jobs: list[Job], role_titles: list[str], goal_terms: list[str]) -> list[Job]:
    """The jobs that show the most of what the user asked for first, then the best title match
    to the planned roles, then the most recent."""
    words = {w for t in role_titles for w in _WORD.findall(t.lower()) if len(w) > 2}
    by_date = sorted(jobs, key=lambda j: j.posted_at, reverse=True)

    def closeness(job: Job) -> tuple[int, int]:
        overlap = len(words & set(_WORD.findall(job.title.lower())))
        return -goal_hits(job, goal_terms), -overlap

    return sorted(by_date, key=closeness)


def filter_jobs(
    jobs: list[Job],
    request: SearchRequest,
    role_titles: list[str],
    location: str,
    limit: int,
    goal_terms: list[str] | None = None,
) -> tuple[list[Job], dict[str, int]]:
    """The jobs worth reading and ranking, and how many each cut dropped."""
    terms = goal_terms or []
    if request.companies or request.roles:
        return _filter_targeted(jobs, request, role_titles, location, limit, terms)
    years = user_years(request)
    unique = dedupe(jobs)
    near = [j for j in unique if not far_from(location, j.location)]
    fitting = [j for j in near if not too_senior(j, years)]
    kept = order_jobs(fitting, role_titles, terms)[:limit]
    counts = {
        "jobs": len(jobs),
        "duplicates": len(jobs) - len(unique),
        "far_away": len(unique) - len(near),
        "too_senior": len(near) - len(fitting),
        "over_limit": len(fitting) - len(kept),
    }
    return kept, counts


def _filter_targeted(
    jobs: list[Job],
    request: SearchRequest,
    role_titles: list[str],
    location: str,
    limit: int,
    goal_terms: list[str],
) -> tuple[list[Job], dict[str, int]]:
    """`filter_jobs` for a search limited to companies or roles. What the user asked for beats
    their profile: experience never drops a job, nor does location when they named companies.
    Both only decide who goes first when `limit` cuts the list."""
    years = user_years(request)
    unique = dedupe(jobs)
    near = (
        unique if request.companies else [j for j in unique if not far_from(location, j.location)]
    )
    wanted = [*request.roles, *role_titles]

    def misfit(job: Job) -> tuple[bool, int]:
        off_role = bool(request.roles) and not title_matches(job, wanted)
        return off_role, far_from(location, job.location) + too_senior(job, years)

    kept = sorted(order_jobs(near, wanted, goal_terms), key=misfit)[:limit]
    counts = {
        "jobs": len(jobs),
        "duplicates": len(jobs) - len(unique),
        "far_away": len(unique) - len(near),
        "too_senior": 0,
        "over_limit": len(near) - len(kept),
    }
    return kept, counts


def drop_other_companies(postings: list[JobPosting], targets: Targets) -> list[JobPosting]:
    """Without the postings whose text showed them to be another employer's. One that still
    names no company stays: the ranker names it."""
    kept = []
    for posting in postings:
        company = targets.companies.match(posting.company)
        if company:
            kept.append(posting.model_copy(update={"company": company}))
        elif not posting.company.strip():
            kept.append(posting)
    return kept


def no_jobs_update(state: PipelineState, reason: str, trace: list[TraceStep]) -> dict:
    """The update when no posting is left to rank. If a BuiltInNYC company search listed
    companies, those are not an error (before job ranking such a search returned them):
    the results are empty, with a summary that says why and names the companies. Otherwise
    it is an error, which ends the graph."""
    listed = state.get("listed_companies", [])
    request = state.get("request")
    if request and (request.companies or request.roles):
        return {"postings": [], "error": nothing_found(request), "trace": trace}
    if not listed:
        return {
            "postings": [],
            "error": f"{reason} Try broadening what you're looking for.",
            "trace": trace,
        }
    names = ", ".join(c.name for c in listed[:8]) + (", and more" if len(listed) > 8 else "")
    summary = (
        f"{reason} BuiltInNYC listed {len(listed)} companies that "
        f"are hiring ({names}), but none of their job postings could be ranked for you. "
        "Try broadening what you're looking for, or search again."
    )
    trace.append(
        TraceStep(
            step="filter",
            source="filter",
            count=0,
            note=f"no jobs to rank; empty results because {len(listed)} listed companies",
        )
    )
    return {
        "postings": [],
        "results": SearchResults(summary=summary, companies=[]),
        "trace": trace,
    }


def filter_node(state: PipelineState) -> dict:
    request, plan = state["request"], state["plan"]
    jobs = state["jobs"]
    status(f"Filtering {plural(len(jobs), 'job')}")
    kept, counts = filter_jobs(
        jobs,
        request,
        plan.role_titles,
        request.location or plan.location,
        config.RANK_MAX_JOBS,
        plan.goal_terms,
    )
    on_goal = sum(goal_hits(j, plan.goal_terms) > 0 for j in kept)
    trace = [
        TraceStep(
            step="filter",
            source="filter",
            args={
                **counts,
                "user_years": user_years(request),
                "limit": config.RANK_MAX_JOBS,
                "on_goal": on_goal,
            },
            count=len(kept),
        )
    ]
    if not kept:
        return no_jobs_update(
            state,
            "No job postings were left to rank after filtering by location and experience.",
            trace,
        )
    status(f"Reading {plural(len(kept), 'posting')}")
    completed, read_trace = complete_jobs(kept, max_reads=len(kept))
    trace += read_trace
    targets = Targets.of(request, plan)
    postings, args = completed, {"stage": "completed", "too_senior": 0}
    if targets.limit_companies:
        postings = drop_other_companies(completed, targets)
        args["other_company"] = len(completed) - len(postings)
    if not targets:
        years = user_years(request)
        postings = [p for p in completed if not too_senior(p, years)]
        args["too_senior"] = len(completed) - len(postings)
    trace.append(
        TraceStep(
            step="filter",
            source="filter",
            args=args,
            count=len(postings),
            note="years_required re-checked on the posting text",
        )
    )
    if not postings:
        return no_jobs_update(
            state, "Every posting asked for far more experience than you have.", trace
        )
    return {"postings": postings, "trace": trace}
