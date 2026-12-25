"""The `find_jobs` node: board searches into `Job`s."""

import logging
import math
from collections.abc import Callable
from typing import TypeVar

from pydantic import BaseModel

import ats
import config
import tools
from boards import BoardsConfig, is_on
from builtin_nyc.models import CompanyFilter, JobFilter
from conservation_jobboard.models import JobFilter as ConservationJobFilter
from pipeline.state import (
    ListedCompany,
    PipelineState,
    SearchPlan,
)
from pipeline.steps.collect import GOOGLE_PER_QUERY, JobCollector, JobSearch
from pipeline.steps.common import call, short, status
from pipeline.steps.company_jobs import find_company_jobs
from pipeline.steps.plan import MIN_JOBS_BEFORE_GOOGLE, google_fallback_query
from pipeline.targets import Targets, nothing_found
from schemas import SearchRequest, TraceStep
from usajobs.models import JobFilter as UsajobsFilter

log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


# ------------------------------------------------------------------------- find_jobs


BUILTIN_PER_QUERY = 15
"""Jobs asked of one BuiltInNYC / Conservation Job Board query (the tools' default)."""


def _builtin_searches(plan: SearchPlan) -> list[JobSearch]:
    """The planned BuiltInNYC searches."""
    searches: list[JobSearch] = []
    for q in plan.builtin_jobs:
        job_filter = JobFilter(
            search=q.search.strip() or None,
            category=q.category,
            experience_levels=q.experience_levels,
            remote_preferences=q.remote_preferences,
        )
        searches.append(
            (
                "builtin_nyc",
                BUILTIN_PER_QUERY,
                "builtin_jobs",
                f"BuiltInNYC jobs for “{short(q.search or 'all roles')}”",
                q.model_dump(mode="json"),
                lambda n, f=job_filter: tools.builtin_jobs(f, n),
            )
        )
    return searches


def _conservation_searches(plan: SearchPlan) -> list[JobSearch]:
    """The planned Conservation Job Board searches."""
    searches: list[JobSearch] = []
    for q in plan.conservation_jobs:
        conservation_filter = ConservationJobFilter(
            keyword=q.keyword.strip() or None,
            categories=q.categories,
            locations=q.locations,
            experience_levels=q.experience_levels,
        )
        what = q.keyword or ", ".join(q.categories) or "all roles"
        searches.append(
            (
                "conservation",
                BUILTIN_PER_QUERY,
                "conservation_jobs",
                f"Conservation Job Board for “{short(what)}”",
                q.model_dump(mode="json"),
                lambda n, f=conservation_filter: tools.conservation_jobs(f, n),
            )
        )
    return searches


def _usajobs_searches(plan: SearchPlan) -> list[JobSearch]:
    """The planned USAJOBS searches."""
    searches: list[JobSearch] = []
    for uq in plan.usajobs:
        location = uq.location.strip()
        remote = location.lower() == "remote"
        usajobs_filter = UsajobsFilter(
            keyword=uq.keywords.strip() or None,
            location=None if remote else location or None,
            agencies=uq.agencies,
            remote=True if remote else None,
        )
        what = uq.keywords or ", ".join(uq.agencies) or "federal jobs"
        searches.append(
            (
                "usajobs",
                config.USAJOBS_RESULTS,
                "usajobs",
                f"USAJOBS for “{short(what)}”",
                uq.model_dump(mode="json"),
                lambda n, f=usajobs_filter: tools.usajobs_jobs(f, n),
            )
        )
    return searches


def _job_searches(plan: SearchPlan, boards: BoardsConfig) -> list[JobSearch]:
    """Every planned job search of a board that is on, in order. Searches of boards that
    are off (or unavailable) are never built, whatever the plan says."""
    searches: list[JobSearch] = []
    if is_on(boards, "builtin_nyc"):
        searches += _builtin_searches(plan)
    if is_on(boards, "conservation"):
        searches += _conservation_searches(plan)
    if is_on(boards, "usajobs"):
        searches += _usajobs_searches(plan)
    if is_on(boards, "google"):
        searches += [google_job_search(query) for query in plan.google_queries]
    return searches


def google_job_search(query: str) -> JobSearch:
    return (
        "google",
        GOOGLE_PER_QUERY,
        "google_search",
        f"Google for “{short(query)}”",
        {"query": query},
        lambda n: tools.google_search(query, n),
    )


JobRunner = Callable[[JobSearch], int]
"""Runs one job search within its board's remaining allowance; returns the jobs it added."""


def _ats_allowance(max_jobs: int) -> int:
    """Boards a provider may read for `max_jobs` jobs (`ATS_JOBS_PER_BOARD` jobs each)."""
    return math.ceil(max_jobs / config.ATS_JOBS_PER_BOARD)


def _search_boards(
    label: str,
    args: dict[str, str],
    fetched: set[tuple[str, str]],
    limit: int,
    trace: list[TraceStep],
) -> list[dict]:
    """One Google search for a provider's boards (`args`: provider, keywords, location), as
    its own trace step. Returns the first `limit` boards not read yet; none if it failed."""
    what = f"{label} boards for “{short(args['keywords'])}”"
    status(f"Searching Google for {what}")
    found, step = call(
        "find_jobs",
        "ats_boards",
        args,
        lambda: tools.ats_boards(args["provider"], args["keywords"], args["location"]),
    )
    trace.append(step)
    if found is None:
        status(f"{what} failed: {short(step.error, 120)}")
        return []
    new = [b for b in found if (b["provider"], b["slug"].lower()) not in fetched][:limit]
    step.note = f"{len(new)} new boards read"
    return new


def _ats_searches(
    plan: SearchPlan,
    boards: BoardsConfig,
    run: JobRunner,
    budget: dict[str, int],
    trace: list[TraceStep],
) -> None:
    """For every planned ATS query and provider that is on: a Google `site:` search for
    boards, then each new board's postings from its API.

    Every provider has its own allowance from its `max_jobs` (`budget[provider]` jobs and
    `_ats_allowance` boards), so one provider can't use up another's: Greenhouse, searched
    first, no longer starves Lever, Ashby and Workable. Every board search and board read is
    its own trace step; a failing one is skipped.
    """
    providers = [p for p in ats.PROVIDERS.values() if is_on(boards, p.name)]
    allowed = {p.name: _ats_allowance(boards[p.name].max_jobs) for p in providers}
    read = {p.name: 0 for p in providers}
    fetched: set[tuple[str, str]] = set()
    for q in plan.ats_jobs:
        for provider in providers:
            if budget[provider.name] <= 0 or read[provider.name] >= allowed[provider.name]:
                continue
            keywords, location = q.keywords.strip(), q.location.strip()
            args = {"provider": provider.name, "keywords": keywords, "location": location}
            limit = allowed[provider.name] - read[provider.name]
            new = _search_boards(provider.label, args, fetched, limit, trace)
            for board in new:
                if budget[provider.name] <= 0:
                    break
                fetched.add((board["provider"], board["slug"].lower()))
                read[provider.name] += 1
                run(
                    (
                        provider.name,
                        config.ATS_JOBS_PER_BOARD,
                        "ats_jobs",
                        f"{provider.label} board “{board['slug']}”",
                        {**args, "board": board["slug"], "job_ids": board["job_ids"]},
                        lambda n, b=board, k=keywords, loc=location: tools.ats_jobs(
                            b["provider"], b["slug"], k, loc, job_ids=b["job_ids"], n=n
                        ),
                    )
                )


def _planned_searches(
    plan: SearchPlan, request: SearchRequest, collector: JobCollector
) -> list[ListedCompany]:
    """Run the plan's searches, adding their jobs to `collector`; returns the companies the
    BuiltInNYC company search listed."""
    boards, trace = request.boards, collector.trace
    for search in _job_searches(plan, boards):
        collector.run(search)
    _ats_searches(plan, boards, collector.run, collector.budget, trace)
    if (
        len(collector.jobs) < MIN_JOBS_BEFORE_GOOGLE
        and not plan.google_queries
        and is_on(boards, "google")
        and collector.budget["google"] > 0
    ):
        collector.run(google_job_search(google_fallback_query(plan, request)))
        trace[-1].note += "; fallback: too few jobs from the planned sources"

    listed: list[ListedCompany] = []
    for q in plan.builtin_companies if is_on(boards, "builtin_nyc") else []:
        company_filter = CompanyFilter(
            industries=q.industries, tech_stack=q.tech_stack, hiring_only=True
        )
        status(f"Browsing BuiltInNYC companies in {short(', '.join(q.industries) or 'all')}")
        found, step = call(
            "find_jobs",
            "builtin_companies",
            q.model_dump(mode="json"),
            lambda f=company_filter: tools.builtin_companies(f),
        )
        trace.append(step)
        for raw in found or []:
            about = raw.get("mission") or raw.get("description") or ""
            listed.append(ListedCompany(name=raw["name"], url=raw.get("url") or "", about=about))
    return listed


def find_jobs_node(state: PipelineState) -> dict:
    plan, request = state["plan"], state["request"]
    boards = request.boards
    collector = JobCollector(boards)
    trace = collector.trace
    targets = Targets.of(request, plan)

    off = [board_id for board_id, setting in boards.items() if not setting.enabled]
    if off:
        trace.append(
            TraceStep(
                step="find_jobs",
                source="boards",
                args={"off": off},
                note="not searched, turned off: " + ", ".join(off),
            )
        )
    wanted = bool(plan.usajobs) or targets.limit_companies
    if wanted and boards["usajobs"].enabled and not config.usajobs_configured():
        trace.append(
            TraceStep(
                step="find_jobs",
                source="usajobs",
                args={"queries": len(plan.usajobs)},
                note="skipped: USAJOBS_API_KEY and USAJOBS_EMAIL are not both configured",
            )
        )
    listed: list[ListedCompany] = []
    if targets.limit_companies:
        find_company_jobs(targets, request.location or plan.location, collector)
    else:
        listed = _planned_searches(plan, request, collector)

    update: dict = {"jobs": collector.jobs, "listed_companies": listed, "trace": trace}
    if not collector.jobs and not listed:
        update["error"] = _no_jobs_message(request, targets, trace)
    return update


def _no_jobs_message(request: SearchRequest, targets: Targets, trace: list[TraceStep]) -> str:
    if not targets:
        return (
            "No job postings found. Every job source failed or returned nothing; "
            "try broadening what you're looking for."
        )
    failed = any(step.error for step in trace)
    return nothing_found(request) + (" Some boards could not be reached." if failed else "")
