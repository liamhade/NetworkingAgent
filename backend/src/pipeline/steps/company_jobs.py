"""The searches of `find_jobs` when the user named companies: each company by name, on every
board that is on, instead of the plan's queries.

1. ATS boards, looked up directly from the company's name through their public APIs.
2. BuiltInNYC, the Conservation Job Board and USAJOBS, with the name as the keyword. Their
   search is full text, so it returns other employers too.
3. Google, only for companies that still have no job.

A job counts against its board's limit only once it is known to be at a target company, and
the limit is shared between the companies that have jobs there.
"""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import ats
import tools
from boards import is_on
from builtin_nyc.models import JobFilter
from conservation_jobboard.models import JobFilter as ConservationJobFilter
from pipeline.state import Job
from pipeline.steps.collect import GOOGLE_PER_QUERY, JobCollector, _job_from
from pipeline.steps.common import call, plural, short, status
from pipeline.steps.filter import far_from
from pipeline.targets import Targets, is_job_list, is_landing_page, role_words, slugs, title_overlap
from schemas import TraceStep
from usajobs.models import JobFilter as UsajobsFilter

RESULTS_PER_COMPANY = 50
"""Results asked of a full-text board per company, most of which may be other employers."""
ATS_WORKERS = 8
MAX_QUERY_ROLES = 4
MAX_QUERY_ROLE_WORDS = 5
"""A longer role is a description; Google gets the plan's short titles for it instead."""

_KEYWORD_BOARDS: list[tuple[str, str, str, Callable[[str], list]]] = [
    (
        "builtin_nyc",
        "builtin_jobs",
        "BuiltInNYC",
        lambda name: tools.builtin_jobs(JobFilter(search=name), RESULTS_PER_COMPANY),
    ),
    (
        "conservation",
        "conservation_jobs",
        "Conservation Job Board",
        lambda name: tools.conservation_jobs(
            ConservationJobFilter(keyword=name), RESULTS_PER_COMPANY
        ),
    ),
    (
        "usajobs",
        "usajobs",
        "USAJOBS",
        lambda name: tools.usajobs_jobs(UsajobsFilter(keyword=name), RESULTS_PER_COMPANY),
    ),
]
"""(board id, source, label, search by company name) of the boards with a keyword search."""


def _at_target(job: Job, targets: Targets) -> Job | None:
    """`job` with its company in the user's spelling, or None if it is another employer's."""
    matcher = targets.companies
    if job.source == "google_search":
        if is_landing_page(job.url) or is_job_list(job.title):
            return None
        company = matcher.match_url(job.url)
        if company is None:
            # A job site's page that names the company: keep it without an employer. The
            # ranker names one, and the check after ranking decides.
            return job if matcher.mentioned(job.title) else None
    else:
        company = matcher.match(job.company)
    return job.model_copy(update={"company": company}) if company else None


def _best_first(jobs: list[Job], targets: Targets, location: str) -> list[Job]:
    """By title overlap with the wanted roles, then nearer jobs, then the most recent. Titles
    only order the jobs: similar roles can be worded differently."""
    recent = sorted(jobs, key=lambda j: j.posted_at, reverse=True)
    return sorted(
        recent,
        key=lambda j: (
            -title_overlap(j.title, targets.role_titles),
            far_from(location, j.location),
        ),
    )


def _share(
    board_id: str, found: list[tuple[list[Job], TraceStep]], collector: JobCollector
) -> None:
    """Add each company's jobs, the board's budget split evenly between the companies that
    have any. The one with the fewest goes first, so what it leaves goes to the others."""
    waiting = sorted((f for f in found if f[0]), key=lambda f: len(f[0]))
    for i, (jobs, step) in enumerate(waiting):
        left = max(0, collector.budget[board_id])
        limit = -(-left // (len(waiting) - i))  # rounded up
        added = collector.add(board_id, jobs, limit)
        step.note = f"{added} new of {len(jobs)} at the company" + (
            f"; {board_id} limit {collector.boards[board_id].max_jobs}" if limit < len(jobs) else ""
        )


def _search(
    source: str, args: dict[str, Any], fn: Callable[[], list], targets: Targets, location: str
) -> tuple[list[Job], TraceStep]:
    """One company search: its jobs at target companies, best first, and the trace step."""
    raw, step = call("find_jobs", source, args, fn)
    if raw is None:
        return [], step
    jobs = [_at_target(_job_from(source, r), targets) for r in raw]
    kept = _best_first([j for j in jobs if j is not None], targets, location)
    step.note = f"0 new; {len(raw)} results, none at the company" if raw else "none found"
    return kept, step


def _ats_jobs(targets: Targets, location: str, collector: JobCollector) -> None:
    """Look every company up on every ATS provider that is on, in parallel."""
    matcher = targets.companies
    providers = [p for p in ats.PROVIDERS.values() if is_on(collector.boards, p.name)]
    if not providers:
        return
    status(f"Looking up company boards on {short(', '.join(p.label for p in providers))}")

    def probe(provider: str, company: str) -> tuple[list[Job], TraceStep]:
        tried = slugs(matcher.names(company))
        return _search(
            "ats_company_jobs",
            {"provider": provider, "company": company, "slugs": tried},
            lambda: tools.ats_company_jobs(
                provider, tried, lambda name: matcher.match(name) == company
            ),
            targets,
            location,
        )

    with ThreadPoolExecutor(max_workers=ATS_WORKERS, thread_name_prefix="ats-company") as pool:
        futures = {
            p.name: [pool.submit(probe, p.name, c) for c in matcher.companies] for p in providers
        }
    for name, pending in futures.items():
        found = [f.result() for f in pending]
        collector.trace += [step for _, step in found]
        _share(name, found, collector)


def _google_query(company: str, targets: Targets) -> str:
    """`"Ramp" "Data Analyst" OR "BI Analyst" jobs`. Google binds OR to its neighbours.

    Without target roles these are the plan's titles for the profile: the company's name with
    "careers" finds its careers pages, not its postings."""
    names = [r.replace('"', " ").strip() for r in targets.role_titles]
    short_names = [n for n in names if role_words(n) and len(n.split()) <= MAX_QUERY_ROLE_WORDS]
    unique = list({n.lower(): n for n in reversed(short_names)}.values())[::-1]
    roles = " OR ".join(f'"{n}"' for n in unique[:MAX_QUERY_ROLES])
    return f'"{company}" {roles or "careers"} jobs'


def find_company_jobs(targets: Targets, location: str, collector: JobCollector) -> None:
    """Add the open jobs at the target companies to `collector` (see the module docstring)."""
    boards, companies = collector.boards, targets.companies.companies
    _ats_jobs(targets, location, collector)
    for board_id, source, label, search in _KEYWORD_BOARDS:
        if not is_on(boards, board_id):
            continue
        found = []
        for company in companies:
            status(f"Searching {label} for {short(company)}")
            found.append(
                _search(
                    source,
                    {"company": company},
                    lambda c=company, s=search: s(c),
                    targets,
                    location,
                )
            )
        collector.trace += [step for _, step in found]
        _share(board_id, found, collector)
    if is_on(boards, "google"):
        have = {job.company for job in collector.jobs}
        found = []
        for company in companies:
            if company in have:
                continue
            query = _google_query(company, targets)
            status(f"Searching Google for “{short(query)}”")
            found.append(
                _search(
                    "google_search",
                    {"query": query, "company": company},
                    lambda q=query: tools.google_search(q, GOOGLE_PER_QUERY),
                    targets,
                    location,
                )
            )
        collector.trace += [step for _, step in found]
        _share("google", found, collector)
    status(f"Found {plural(len(collector.jobs), 'job')} at {short(', '.join(companies))}")
