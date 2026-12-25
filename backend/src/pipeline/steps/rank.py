"""The `rank_jobs` node: one structured-output call over compact cards of the completed jobs."""

import json
import logging
from urllib.parse import urlsplit

from langchain_core.language_models import BaseChatModel

import config
import prompts
from pipeline.state import (
    ChosenCompany,
    JobPosting,
    JobRank,
    JobRanking,
    ListedCompany,
    PipelineState,
    RankedJob,
    SearchPlan,
)
from pipeline.steps.common import (
    call,
    format_profile,
    name_key,
    plural,
    scored,
    status,
    structured,
)
from pipeline.targets import Targets, nothing_found, title_matches
from schemas import TraceStep

log = logging.getLogger(__name__)

MAX_PEOPLE_KEYWORDS = 2
CARD_REQUIREMENTS_CHARS = 700
"""Characters of a posting's requirements excerpt on its card (some 300 tokens per card with
`about`)."""


CARD_ABOUT_CHARS = 220
"""Characters of the posting's opening on its card: what the employer and the team do, which
the requirements rarely say."""

GOAL_WEIGHT = 0.6
"""Share of `goal_match` in a job's score; the rest is `background_fit`."""
WEAK_SCORE = 40
"""A side at or below this is a mismatch, and then the job scores no more than that side."""
MIN_ON_GOAL_JOBS = 3
"""Jobs that aren't what the user asked for, or are out of their reach, are left out when at
least this many others remain."""
OUT_OF_REACH = 25
"""A `background_fit` at or below this is a job they can't get (a required PhD, 10+ years)."""


def combined_score(goal_match: int, background_fit: int) -> int:
    """One 0-100 score from how much the user wants the job and how well they qualify.

    What they asked for weighs more, but neither makes up for a mismatch on the other: a
    perfect job they can't get, or an easy one they don't want, stays at the weak side."""
    goal, fit = scored(goal_match), scored(background_fit)
    weakest = min(goal, fit)
    if weakest <= WEAK_SCORE:
        return weakest
    return round(GOAL_WEIGHT * goal + (1 - GOAL_WEIGHT) * fit)


def _excerpt(text: str, limit: int) -> str:
    """At most `limit` characters, cut at a word boundary with an ellipsis."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    return (cut.rsplit(" ", 1)[0] if " " in cut[limit // 2 :] else cut).rstrip(" ,;:-") + "…"


def job_card(job: JobPosting) -> str:
    """One compact JSON line per job: what the ranker judges it by."""
    # Text that starts with the requirements would only repeat them.
    opening = _excerpt(job.description, CARD_ABOUT_CHARS) if job.description else ""
    about = opening or (_excerpt(job.summary, CARD_ABOUT_CHARS) if job.requirements else "")
    requirements = _excerpt(job.requirements or job.summary, CARD_REQUIREMENTS_CHARS)
    card = {
        "id": job.id,
        "title": job.title,
        "company": job.company,
        "location": job.location,
        "salary": job.salary,
        "years_required": job.years_required,
        "level": job.level,
        "about": "" if requirements.startswith(about.rstrip("…")) else about,
        "requirements": requirements,
        "url": job.url if not job.company else "",
    }
    return json.dumps({k: v for k, v in card.items() if v}, ensure_ascii=False)


def _employer(job: JobPosting, named: str = "") -> str:
    """The job's company; else the one the ranker named; else the posting's site."""
    return (
        job.company.strip()
        or named.strip()
        or urlsplit(job.url).netloc.removeprefix("www.")
        or "Unknown employer"
    )


def _off_target(job: JobPosting, entry: JobRank, targets: Targets) -> str:
    """Why a ranked job is outside the search's targets, or ""."""
    if targets.roles and not entry.matches_role:
        return "not similar to the target roles"
    company = job.company.strip() or entry.company.strip()
    if targets.limit_companies and not targets.companies.match(company):
        return f"not at a target company ({company or 'unknown employer'})"
    return ""


def _fallback_jobs(jobs: list[JobPosting], targets: Targets) -> list[JobPosting]:
    """The jobs code alone can tell are on target, for when the ranking call failed."""
    if targets.limit_companies:
        jobs = [j for j in jobs if targets.companies.match(j.company)]
    if targets.roles:
        jobs = [j for j in jobs if title_matches(j, targets.role_titles)]
    else:
        # Google also returns a company's other pages, which only the ranker tells from postings.
        jobs = [j for j in jobs if j.source != "google_search"]
    return jobs


def _pick(
    ranking: JobRanking, by_id: dict[str, JobPosting], targets: Targets | None
) -> tuple[dict[str, tuple[int, int, JobRank]], list[str]]:
    """The ranker's usable entries by job id, as (score, ranker position, entry), and what
    was dropped: unknown ids, duplicates and, with `targets`, jobs off target."""
    picked: dict[str, tuple[int, int, JobRank]] = {}
    dropped: list[str] = []
    for position, entry in enumerate(ranking.jobs):
        job_id = entry.id.strip()
        if job_id not in by_id:
            dropped.append(f"{job_id}: not a gathered job")
        elif job_id in picked:
            dropped.append(f"{job_id}: duplicate")
        elif targets and (reason := _off_target(by_id[job_id], entry, targets)):
            dropped.append(f"{job_id}: {reason}")
        else:
            score = combined_score(entry.goal_match, entry.background_fit)
            picked[job_id] = (score, position, entry)
    return picked, dropped


def _drop_unfit(picked: dict[str, tuple[int, int, JobRank]]) -> list[str]:
    """Remove jobs off the user's goal or out of their reach, when enough others are left.
    Returns what was dropped."""
    unfit = {
        i: "not what the user is looking for" if e.goal_match <= WEAK_SCORE else "out of reach"
        for i, (_, _, e) in picked.items()
        if e.goal_match <= WEAK_SCORE or e.background_fit <= OUT_OF_REACH
    }
    if len(picked) - len(unfit) < MIN_ON_GOAL_JOBS:
        return []
    for job_id in unfit:
        del picked[job_id]
    return [f"{job_id}: {reason}" for job_id, reason in unfit.items()]


def _ranked_job(
    job: JobPosting, entry: JobRank, rank: int, score: int, targets: Targets | None
) -> RankedJob:
    company = _employer(job, entry.company)
    if targets and targets.limit_companies:
        company = targets.companies.match(company) or company  # the user's spelling
    updates = {"company": company}
    years = entry.years_required.strip()
    if years:
        updates["years_required"] = years
    return RankedJob(
        job=job.model_copy(update=updates),
        rank=rank,
        score=score,
        goal_match=scored(entry.goal_match),
        background_fit=scored(entry.background_fit),
        reason=entry.reason.strip(),
        alignment=entry.alignment.strip() or entry.reason.strip(),
        years_required=updates.get("years_required", job.years_required),
    )


def validate_ranking(
    ranking: JobRanking,
    jobs: list[JobPosting],
    max_jobs: int,
    targets: Targets | None = None,
) -> tuple[list[RankedJob], dict[str, list[str]], list[str]]:
    """Keep only job ids that exist, once each, best score first (the ranker's order breaks
    ties), at most `max_jobs`. Returns the ranked jobs, people keywords by company name key
    and what was dropped. No cap per company.

    With `targets`, jobs the ranker says are not similar to the target roles and jobs at other
    companies are dropped first, so they never take a place from one that fits. Without them,
    jobs that aren't what the user asked for (`goal_match` at most `WEAK_SCORE`) or are out of
    their reach (`background_fit` at most `OUT_OF_REACH`) are dropped when enough others are
    left."""
    by_id = {j.id: j for j in jobs}
    picked, dropped = _pick(ranking, by_id, targets)
    if not targets:
        dropped += _drop_unfit(picked)
    order = sorted(picked.values(), key=lambda item: (-item[0], item[1]))
    ranked = [
        _ranked_job(by_id[entry.id.strip()], entry, rank, score, targets)
        for rank, (score, _, entry) in enumerate(order[:max_jobs], start=1)
    ]
    dropped += [f"{e.id.strip()}: over the limit of {max_jobs}" for _, _, e in order[max_jobs:]]
    keywords: dict[str, list[str]] = {}
    for company in ranking.companies:
        words = [k.strip() for k in company.people_keywords if k.strip()]
        keywords.setdefault(name_key(company.company), words[:MAX_PEOPLE_KEYWORDS])
    return ranked, keywords, dropped


def default_ranking(jobs: list[JobPosting], max_jobs: int) -> list[RankedJob]:
    """Used when the ranking call fails: the filter's order, every job at a neutral score."""
    return [
        RankedJob(
            job=job.model_copy(update={"company": _employer(job)}),
            rank=i,
            score=50,
            reason="Not scored: the ranking call failed.",
            years_required=job.years_required,
        )
        for i, job in enumerate(jobs[:max_jobs], start=1)
    ]


def build_chosen(
    ranked: list[RankedJob],
    keywords: dict[str, list[str]],
    listed: list[ListedCompany],
    plan: SearchPlan,
) -> list[ChosenCompany]:
    """Companies in the order of their best job; `score` is that job's score."""
    about = {name_key(c.name): c for c in listed}
    default = [*plan.role_titles[:1], "recruiter"]
    groups: dict[str, ChosenCompany] = {}
    for item in ranked:
        key = name_key(item.job.company)
        company = groups.get(key)
        if company is None:
            info = about.get(key)
            company = groups[key] = ChosenCompany(
                name=item.job.company,
                url=item.job.company_url or (info.url if info else ""),
                about=info.about if info else "",
                score=item.score,
                reason=item.reason,
                people_keywords=keywords.get(key) or default,
            )
        company.jobs.append(item)
    return list(groups.values())


def rank_jobs_node(state: PipelineState, llm: BaseChatModel) -> dict:
    jobs, plan, request = state["postings"], state["plan"], state["request"]
    targets = Targets.of(request, plan)
    status(f"Ranking {plural(len(jobs), 'job')}")
    parts = [
        format_profile(request),
        f"<plan>\nRoles: {', '.join(plan.role_titles)}\nSeniority: {plan.seniority}\n"
        f"Industries: {', '.join(plan.industries)}\nLocation: {plan.location}\n</plan>",
        "<jobs>\n" + "\n".join(job_card(j) for j in jobs) + "\n</jobs>",
    ]
    ranking, trace = call(
        "rank_jobs",
        "llm",
        {"jobs": len(jobs), "model": config.RANK_MODEL},
        lambda: structured(
            llm,
            JobRanking,
            prompts.rank_jobs_prompt(companies=targets.limit_companies, roles=bool(targets.roles)),
            "\n\n".join(parts),
            "rank_jobs",
        ),
    )
    steps = [trace]
    ranked: list[RankedJob] = []
    keywords: dict[str, list[str]] = {}
    if ranking is not None:
        ranked, keywords, dropped = validate_ranking(ranking, jobs, config.MAX_JOBS, targets)
        trace.count = len(ranking.jobs)
        steps.append(
            TraceStep(
                step="rank_jobs",
                source="validate",
                args={
                    "dropped": dropped,
                    "scores": {
                        r.job.id: {"goal": r.goal_match, "background": r.background_fit}
                        for r in ranked
                    },
                },
                count=len(ranked),
            )
        )
    if not ranked and targets:
        # Never fall back to jobs outside what the user asked for.
        fallback = _fallback_jobs(jobs, targets) if ranking is None else []
        if not fallback:
            reason = " The ranking step failed, so only exact titles could be matched."
            failed = ranking is None and bool(targets.roles)
            return {
                "ranked": [],
                "chosen": [],
                "error": nothing_found(request) + (reason if failed else ""),
                "trace": steps,
            }
        jobs = fallback
    if not ranked:
        ranked = default_ranking(jobs, config.MAX_JOBS)
        steps.append(
            TraceStep(
                step="rank_jobs",
                source="validate",
                count=len(ranked),
                note="fallback: the filter's order, not scored",
            )
        )
    chosen = build_chosen(ranked, keywords, state.get("listed_companies", []), plan)
    status("Top jobs: " + ", ".join(f"{r.job.title} ({r.score})" for r in ranked[:3]))
    return {"ranked": ranked, "chosen": chosen, "trace": steps}
