"""The `plan` node: profile to role titles and board queries."""

import logging
import re
from typing import TypeVar

from langchain_core.language_models import BaseChatModel
from pydantic import BaseModel

import ats
import config
import prompts
from boards import on_boards
from pipeline.state import (
    BuiltinJobQuery,
    CompanyAliases,
    PipelineState,
    SearchPlan,
    UsajobsQuery,
)
from pipeline.steps.common import call, format_profile, short, status, structured
from pipeline.steps.shortlist import is_generic
from pipeline.targets import MAX_ALIASES, company_id
from schemas import (
    SearchRequest,
)

log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


MAX_JOB_QUERIES = 3
MAX_GOOGLE_QUERIES = 2
MAX_ATS_QUERIES = 2
MAX_GOAL_TERMS = 8
MIN_JOBS_BEFORE_GOOGLE = 5
"""Fewer jobs than this from the planned sources (and no Google query planned) adds one."""

QUERY_FIELDS = (
    "builtin_jobs",
    "builtin_companies",
    "conservation_jobs",
    "usajobs",
    "ats_jobs",
    "google_queries",
)
"""The plan's searches, one field per job source."""

# ------------------------------------------------------------------------------ plan


def _usajobs_wanted(q: UsajobsQuery) -> bool:
    return bool(q.keywords.strip() or q.location.strip() or q.agencies)


def _user_off(request: SearchRequest, board_id: str) -> bool:
    """True when the user turned the board off (an unavailable board is a different case)."""
    return not request.boards[board_id].enabled


def _ats_user_off(request: SearchRequest) -> bool:
    return all(_user_off(request, name) for name in ats.PROVIDERS)


def turned_off_queries(plan: SearchPlan, request: SearchRequest) -> list[str]:
    """Plan fields that hold queries for boards the user turned off (they get dropped)."""
    planned = {
        "builtin_jobs": bool(plan.builtin_jobs) and _user_off(request, "builtin_nyc"),
        "builtin_companies": bool(plan.builtin_companies) and _user_off(request, "builtin_nyc"),
        "conservation_jobs": bool(plan.conservation_jobs) and _user_off(request, "conservation"),
        "usajobs": bool(plan.usajobs) and _user_off(request, "usajobs"),
        "ats_jobs": bool(plan.ats_jobs) and _ats_user_off(request),
        "google_queries": bool(plan.google_queries) and _user_off(request, "google"),
    }
    return [field for field, dropped in planned.items() if dropped]


def cap_plan(plan: SearchPlan, request: SearchRequest) -> SearchPlan:
    """Enforce the plan's limits and the search's board config (queries for boards the user
    turned off are dropped, even if the LLM planned them); with no source at all, fall back
    to one Google query (when Google is on). Target roles raise the limits so each role gets
    its searches; with target companies every planned search is dropped (see `company_jobs`)."""
    off = turned_off_queries(plan, request)
    roles, companies = len(request.roles), request.companies
    max_jobs, max_ats, max_google = (
        max(cap, roles) for cap in (MAX_JOB_QUERIES, MAX_ATS_QUERIES, MAX_GOOGLE_QUERIES)
    )
    max_usajobs = config.USAJOBS_MAX_QUERIES and max(config.USAJOBS_MAX_QUERIES, roles)
    plan = plan.model_copy(
        update={
            "role_titles": [t.strip() for t in plan.role_titles if t.strip()][
                : prompts.max_role_titles(roles)
            ],
            "goal_terms": [t.strip() for t in plan.goal_terms if t.strip()][:MAX_GOAL_TERMS],
            "builtin_jobs": builtin_searches(plan, max_jobs),
            "builtin_companies": plan.builtin_companies[:1],
            "conservation_jobs": plan.conservation_jobs[:max_jobs],
            "usajobs": [q for q in plan.usajobs if _usajobs_wanted(q)][:max_usajobs],
            "ats_jobs": [q for q in plan.ats_jobs if q.keywords.strip()][:max_ats],
            "google_queries": [q.strip() for q in plan.google_queries if q.strip()][:max_google],
            "company_aliases": _known_aliases(plan, request),
        }
    )
    plan = plan.model_copy(update={field: [] for field in off})
    if companies:
        # `company_jobs` searches every board for the companies itself.
        return plan.model_copy(update={field: [] for field in QUERY_FIELDS})
    if roles:
        plan = plan.model_copy(
            update={
                "builtin_companies": [],  # It would list companies whatever their roles.
                "builtin_jobs": [_any_level(q) for q in plan.builtin_jobs],
                "conservation_jobs": [_any_level(q) for q in plan.conservation_jobs],
            }
        )
    usajobs_usable = bool(plan.usajobs) and config.usajobs_configured()
    if not _user_off(request, "google") and not (
        plan.builtin_jobs
        or plan.conservation_jobs
        or usajobs_usable
        or plan.ats_jobs
        or plan.google_queries
    ):
        plan.google_queries = [google_fallback_query(plan, request)]
    return plan


def _names_category(query: BuiltinJobQuery) -> bool:
    """True when the phrase itself says the category: "product manager" in product-management."""
    words = set(query.search.lower().split())
    return query.category is not None and bool(words & set(query.category.value.split("-")))


def _widen(query: BuiltinJobQuery, seniority: str) -> BuiltinJobQuery:
    """The query without a category that a specific phrase doesn't name (BuiltIn files
    "bioinformatics" jobs under several, so any one hides most of them), and with the user's
    level when they are starting out (else directors fill the results)."""
    updates: dict = {}
    if query.search.strip() and not is_generic(query.search) and not _names_category(query):
        updates["category"] = None
    if not query.experience_levels and re.search(r"\b(entry|junior)\b", seniority, re.I):
        updates["experience_levels"] = ["entry-level", "junior"]
    return query.model_copy(update=updates)


def builtin_searches(plan: SearchPlan, limit: int) -> list[BuiltinJobQuery]:
    """The planned BuiltInNYC searches, plus one for each planned role title that has none:
    the LLM sometimes plans a single search, and each returns only a page of jobs."""
    queries = plan.builtin_jobs[:limit]
    if queries:
        searched = {q.search.strip().lower() for q in queries}
        missing = [t.strip() for t in plan.role_titles if t.strip().lower() not in searched - {""}]
        # Titles no search covers yet come first ("bioinformatics" covers "Bioinformatics Scientist").
        missing.sort(key=lambda t: any(set(s.split()) <= set(t.lower().split()) for s in searched))
        room = min(limit, len(plan.role_titles)) - len(queries)
        queries = queries + [
            queries[0].model_copy(update={"search": title}) for title in missing[: max(0, room)]
        ]
    return [_widen(q, plan.seniority) for q in queries]


def _any_level(query: T) -> T:
    """The query without its experience filter: with target roles, experience only lowers a
    job's score."""
    return query.model_copy(update={"experience_levels": []})


def _known_aliases(plan: SearchPlan, request: SearchRequest) -> list[CompanyAliases]:
    """Aliases of the companies the user named, at most `MAX_ALIASES` each."""
    named = {company_id(c): c for c in request.companies}
    return [
        CompanyAliases(
            company=named[company_id(entry.company)],
            aliases=[a.strip() for a in entry.aliases if a.strip()][:MAX_ALIASES],
        )
        for entry in plan.company_aliases
        if company_id(entry.company) in named
    ]


def google_fallback_query(plan: SearchPlan, request: SearchRequest) -> str:
    wanted = request.roles[0] if request.roles else request.looking_for
    role = plan.role_titles[0] if plan.role_titles else short(wanted, 50)
    location = plan.location or request.location
    return f'"{role}" jobs {location}'.strip()


def plan_node(state: PipelineState, llm: BaseChatModel) -> dict:
    request = state["request"]
    if not on_boards(request.boards):
        return {
            "error": "Every job board is turned off (or unavailable). Turn at least one on "
            "in the search boards panel.",
            "trace": [],
        }
    system = prompts.plan_prompt(request.boards, companies=request.companies, roles=request.roles)
    plan, trace = call(
        "plan",
        "llm",
        {},
        lambda: structured(llm, SearchPlan, system, format_profile(request), "plan"),
    )
    if plan is None:
        return {"error": f"Could not plan the search: {trace.error}", "trace": [trace]}
    dropped = turned_off_queries(plan, request)
    plan = cap_plan(plan, request)
    trace.args = plan.model_dump(mode="json")
    if dropped:
        trace.note = f"dropped queries for boards turned off: {', '.join(dropped)}"
    roles = ", ".join(plan.role_titles) or "your target roles"
    status(f"Planning: {roles}" + (f" ({plan.seniority})" if plan.seniority else ""))
    return {"plan": plan, "trace": [trace]}
