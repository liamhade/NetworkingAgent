"""Searches limited to companies and/or roles, through the whole graph. Mocked LLM and sources."""

import re
from typing import Any

import pytest
from langchain_core.runnables import RunnableLambda
from pipeline_fakes import REQUEST, FakeSources, ats_job, job_url, plan

import config
import pipeline
import prompts
from boards import catalog
from builtin_nyc.models import ExperienceLevel
from pipeline import steps
from pipeline.state import (
    AtsJobQuery,
    BuiltinCompanyQuery,
    BuiltinJobQuery,
    CompanyAliases,
    CompileNotes,
    Job,
    JobPosting,
    JobRank,
    JobRanking,
    SearchPlan,
)
from pipeline.steps.filter import drop_other_companies
from pipeline.targets import Targets
from schemas import ErrorEvent, ResultEvent, SearchRequest, TraceEvent


@pytest.fixture
def sources(monkeypatch: pytest.MonkeyPatch) -> FakeSources:
    monkeypatch.setattr(config, "PEOPLE_AUTO_COMPANIES", 0)
    return FakeSources(monkeypatch)


def limited(on: tuple[str, ...] | None = None, limit: int = 20, **targets: Any) -> SearchRequest:
    """`REQUEST` with targets, on the boards `on` (default: all)."""
    boards = {b.id: {"enabled": on is None or b.id in on, "max_jobs": limit} for b in catalog()}
    return SearchRequest.model_validate(REQUEST.model_dump() | {"boards": boards} | targets)


def builtin_job(i: int, company: str, title: str = "Data Analyst", **fields: Any) -> dict:
    base = {"title": title, "url": job_url(i), "company": company, "location": "New York, NY"}
    return base | fields


def rank_all(**overrides: JobRank) -> Any:
    """A ranker that returns every card it is shown, best first, with `overrides` by job id."""
    return lambda ids: JobRanking(
        jobs=[
            overrides.get(i)
            or JobRank(
                id=i,
                goal_match=90,
                background_fit=90,
                reason="Fits.",
                alignment="",
                years_required="",
                company="",
            )
            for i in ids
        ],
        companies=[],
    )


def verdict(job_id: str, **fields: Any) -> JobRank:
    base = {
        "goal_match": 95,
        "background_fit": 95,
        "reason": "r",
        "alignment": "",
        "years_required": "",
        "company": "",
    }
    return JobRank.model_validate({"id": job_id} | base | fields)


class Model:
    """`scripted_model` whose ranking answers depend on the cards it was sent."""

    def __init__(self, scripted_model, rank: Any = None, planned: SearchPlan | None = None) -> None:
        self.model = scripted_model(
            structured={
                SearchPlan: planned or plan(),
                JobRanking: JobRanking(jobs=[], companies=[]),
                CompileNotes: CompileNotes(companies=[]),
            }
        )
        rank = rank or rank_all()

        def answer(schema, **kwargs):
            runnable = type(self.model).with_structured_output(self.model, schema, **kwargs)
            if schema is not JobRanking or isinstance(rank, JobRanking):
                return runnable

            def run(messages):
                runnable.invoke(messages)
                if isinstance(rank, Exception):
                    raise rank
                cards = messages[1].content.split("<jobs>")[1]
                return rank(re.findall(r'"id": "(j\d+)"', cards))

            return RunnableLambda(run)

        object.__setattr__(self.model, "with_structured_output", answer)

    def human(self, schema: type) -> str:
        return next(
            c["input"][1].content for c in self.model.structured_calls if c["schema"] is schema
        )


def search(request: SearchRequest, model: Model):
    events = list(pipeline.run_search(request, llm=model.model))
    return events[-1], next((e.steps for e in events if isinstance(e, TraceEvent)), [])


def summary(event: Any) -> str:
    assert isinstance(event, ResultEvent), event
    return event.data.summary


def error(event: Any) -> str:
    assert isinstance(event, ErrorEvent), event
    return event.message


def found(event: Any) -> dict[str, list[str]]:
    assert isinstance(event, ResultEvent), event
    return {c.name: [j.title for j in c.jobs] for c in event.data.companies}


# --- companies only ------------------------------------------------------------------


def test_companies_only_returns_every_role_at_those_companies_and_nothing_else(
    scripted_model, sources
) -> None:
    sources.company_boards = {
        ("ashby", "ramp"): [
            ats_job("Ramp", 1, "Account Executive"),
            ats_job("Ramp", 2, "Staff Engineer") | {"years_required": "12+ years"},
            ats_job("Ramp", 3, "Data Analyst") | {"location": "London, United Kingdom"},
        ]
    }
    sources.jobs = [
        builtin_job(1, "Datadog, Inc.", "Recruiter"),
        builtin_job(2, "Rampart"),
        builtin_job(3, "Etsy"),
    ]
    model = Model(scripted_model)
    event, trace = search(limited(companies=["Ramp", "Datadog"]), model)

    results = found(event)
    assert set(results) == {"Ramp", "Datadog"}  # In the user's spelling.
    # Far and senior jobs are kept; so is every function.
    assert set(results["Ramp"]) == {"Account Executive", "Staff Engineer", "Data Analyst"}
    assert results["Datadog"] == ["Recruiter"]
    assert summary(event).startswith("Ranked 4 jobs at Ramp and Datadog, best fit first.")
    assert "<company>Ramp</company>" in model.human(SearchPlan)
    assert "<company>Datadog</company>" in model.human(JobRanking)


def test_the_plans_own_searches_are_not_run(scripted_model, sources) -> None:
    sources.company_boards = {("ashby", "ramp"): [ats_job("Ramp", 1)]}
    planned = plan(
        builtin_companies=[BuiltinCompanyQuery(industries=["fintech"], tech_stack=[])],
        ats_jobs=[AtsJobQuery(keywords="data analyst", location="")],
        google_queries=["data analyst jobs"],
    )
    search(limited(companies=["Ramp"]), Model(scripted_model, planned=planned))
    assert [f.search for f in sources.called("builtin_jobs")] == ["Ramp"]
    assert [f.keyword for f in sources.called("conservation_jobs")] == ["Ramp"]
    assert not sources.called("ats_boards") and not sources.called("builtin_companies")
    assert not sources.called("google_search")  # Ramp already has a job.


def test_boards_that_are_off_are_not_called(scripted_model, sources) -> None:
    sources.company_boards = {
        ("ashby", "ramp"): [ats_job("Ramp", 1)],
        ("greenhouse", "ramp"): [ats_job("Ramp", 2)],
    }
    search(limited(on=("ashby",), companies=["Ramp"]), Model(scripted_model))
    assert sources.called("ats_company_jobs") == [("ashby", ("ramp",))]
    assert {name for name, _ in sources.calls} == {"ats_company_jobs", "read_page"}


def test_google_is_asked_only_for_companies_without_a_job(scripted_model, sources) -> None:
    sources.company_boards = {("ashby", "ramp"): [ats_job("Ramp", 1)]}
    sources.jobs = []
    sources.google = [
        {"title": "Careers", "url": "https://stripe.com/careers"},
        {"title": "Data Analyst", "url": "https://stripe.com/jobs/listing/1234"},
        {"title": "Stripe hiring Accountant | LinkedIn", "url": "https://linkedin.com/jobs/view/1"},
        {"title": "Stripe partner manager", "url": "https://linkedin.com/jobs/view/2"},
        {"title": "Data Analyst at Plaid", "url": "https://plaid.com/jobs/9"},
    ]
    # Cards: j1 Ramp, then Stripe's. The ranker names the employers of the LinkedIn pages.
    ranker = rank_all(
        j3=verdict("j3", company="Stripe, Inc."), j4=verdict("j4", company="Acme Consulting")
    )
    event, _ = search(limited(companies=["Ramp", "Stripe"]), Model(scripted_model, ranker))
    assert sources.called("google_search") == [
        '"Stripe" "Data Analyst" OR "Analytics Engineer" jobs'
    ]
    results = found(event)
    assert set(results) == {"Ramp", "Stripe"}
    assert len(results["Stripe"]) == 2


def test_the_board_limit_is_shared_across_companies(scripted_model, sources) -> None:
    sources.company_boards = {
        ("ashby", "ramp"): [ats_job("Ramp", i, f"Role {i}") for i in range(50)],
        ("ashby", "notion"): [ats_job("Notion", i, f"Role {i}") for i in range(50)],
        ("ashby", "plaid"): [ats_job("Plaid", 1)],
    }
    request = limited(on=("ashby",), limit=9, companies=["Ramp", "Notion", "Plaid", "Nobody"])
    event, _ = search(request, Model(scripted_model))
    counts = {name: len(jobs) for name, jobs in found(event).items()}
    assert counts == {"Ramp": 4, "Notion": 4, "Plaid": 1}
    assert summary(event).count("None are at Nobody.") == 1


def test_other_employers_do_not_use_up_the_limit(scripted_model, sources) -> None:
    sources.jobs = [builtin_job(i, "Etsy", f"Role {i}") for i in range(10)]
    sources.jobs.append(builtin_job(11, "Ramp"))
    event, _ = search(
        limited(on=("builtin_nyc",), limit=2, companies=["Ramp"]), Model(scripted_model)
    )
    assert found(event) == {"Ramp": ["Data Analyst"]}


def test_aliases_from_the_plan_find_the_company(scripted_model, sources) -> None:
    sources.company_boards = {("greenhouse", "alphabet"): [ats_job("Alphabet", 1)]}
    sources.jobs = []
    aliases = [
        CompanyAliases(company="google", aliases=["Alphabet", "", "Google LLC", "Verily"]),
        CompanyAliases(company="Microsoft", aliases=["LinkedIn"]),
    ]
    capped = steps.cap_plan(plan(company_aliases=aliases), limited(companies=["Google"]))
    assert capped.company_aliases == [
        CompanyAliases(company="Google", aliases=["Alphabet", "Google LLC"])
    ]
    event, _ = search(
        limited(companies=["Google"]), Model(scripted_model, planned=plan(company_aliases=aliases))
    )
    assert found(event) == {"Google": ["Data Analyst"]}


def test_a_posting_that_turns_out_to_be_another_companys_is_dropped() -> None:
    targets = Targets.of(limited(companies=["Ramp"]), plan())
    postings = [
        JobPosting(
            id=f"j{i}", source="google_search", title="x", url=f"https://e.com/{i}", company=c
        )
        for i, c in enumerate(["ramp inc", "Acme", ""])
    ]
    kept = drop_other_companies(postings, targets)
    assert [p.company for p in kept] == ["Ramp", ""]


# --- roles only ----------------------------------------------------------------------


def test_roles_only_drops_other_functions_at_any_company(scripted_model, sources) -> None:
    sources.jobs = [
        builtin_job(1, "Etsy", "BI Analyst"),
        builtin_job(2, "Ramp", "Account Executive"),
        builtin_job(3, "Plaid", "Data Analyst", years_required="12+ years"),
        builtin_job(4, "Notion", "Data Analyst", location="London, United Kingdom"),
    ]
    model = Model(scripted_model, rank_all(j2=verdict("j2", matches_role=False)))
    event, trace = search(limited(on=("builtin_nyc",), roles=["Data Analyst"]), model)
    # The senior job stays; the far one does not (no company was named).
    assert found(event) == {"Etsy": ["BI Analyst"], "Plaid": ["Data Analyst"]}
    validate = next(s for s in trace if s.step == "rank_jobs" and s.source == "validate")
    assert validate.args["dropped"] == ["j2: not similar to the target roles"]
    assert "<role>Data Analyst</role>" in model.human(JobRanking)


def test_role_mismatches_do_not_take_a_place_in_the_top_jobs() -> None:
    jobs = [
        JobPosting(id=f"j{i}", source="x", title="Analyst", url=f"https://e.com/{i}", company="Co")
        for i in (1, 2)
    ]
    ranking = JobRanking(
        jobs=[verdict("j1", goal_match=99, matches_role=False), verdict("j2", background_fit=10)],
        companies=[],
    )
    targets = Targets.of(limited(roles=["Data Analyst"]), plan())
    ranked, _, _ = steps.validate_ranking(ranking, jobs, 1, targets)
    assert [r.job.id for r in ranked] == ["j2"]


def test_target_roles_raise_the_plans_limits() -> None:
    query = BuiltinJobQuery(
        search="x", category=None, experience_levels=[ExperienceLevel.SENIOR], remote_preferences=[]
    )
    planned = plan(
        role_titles=[f"Title {i}" for i in range(20)],
        builtin_jobs=[query] * 9,
        builtin_companies=[BuiltinCompanyQuery(industries=[], tech_stack=[])],
        google_queries=["q"] * 9,
    )
    capped = steps.cap_plan(planned, limited(roles=[f"Role {i}" for i in range(5)]))
    assert (len(capped.role_titles), len(capped.builtin_jobs), len(capped.google_queries)) == (
        10,
        5,
        5,
    )
    assert capped.builtin_companies == []
    assert capped.builtin_jobs[0].experience_levels == []  # Experience must not drop jobs.
    one = steps.cap_plan(planned, limited(roles=["Role"]))
    assert (len(one.role_titles), len(one.builtin_jobs), len(one.google_queries)) == (3, 3, 2)


# --- both ----------------------------------------------------------------------------


def test_both_returns_similar_roles_at_those_companies_only(scripted_model, sources) -> None:
    sources.company_boards = {
        ("ashby", "ramp"): [
            ats_job("Ramp", 1, "Account Executive"),
            ats_job("Ramp", 2, "Analytics Associate"),
            ats_job("Ramp", 3, "Data Analyst"),
        ]
    }
    sources.jobs = [builtin_job(1, "Etsy")]
    # Title overlap orders the cards: j1 Data Analyst, j2 Analytics Associate, j3 the other.
    ranker = rank_all(j3=verdict("j3", matches_role=False))
    event, _ = search(
        limited(companies=["Ramp"], roles=["Data Analyst"]), Model(scripted_model, ranker)
    )
    assert found(event) == {"Ramp": ["Data Analyst", "Analytics Associate"]}


def test_google_queries_name_the_company_and_short_roles(scripted_model, sources) -> None:
    sources.jobs = []
    description = "You will own dashboards and answer questions from the finance team every week"
    planned = plan(role_titles=["Data Analyst", "BI Analyst"])
    request = limited(companies=["Stripe"], roles=["data analyst", description])
    event, _ = search(request, Model(scripted_model, planned=planned))
    assert sources.called("google_search") == ['"Stripe" "data analyst" OR "BI Analyst" jobs']
    assert isinstance(event, ErrorEvent)


# --- nothing found and failures ------------------------------------------------------


def test_nothing_found_is_a_specific_error(scripted_model, sources) -> None:
    sources.jobs = [builtin_job(1, "Etsy")]
    event, _ = search(
        limited(companies=["Stripe", "Ramp"], roles=["Data Analyst"]), Model(scripted_model)
    )
    assert error(event) == (
        'No open positions similar to "Data Analyst" found at Stripe or Ramp on the boards '
        "searched. Turn on more search boards or check the spelling."
    )


def test_a_company_name_that_matches_nothing_does_not_open_the_search(
    scripted_model, sources
) -> None:
    event, _ = search(limited(companies=["!!!"]), Model(scripted_model))
    assert "at !!!" in error(event)


def test_a_failing_board_is_mentioned_and_does_not_stop_the_others(scripted_model, sources) -> None:
    sources.company_boards = {("greenhouse", "ramp"): RuntimeError("down")}
    sources.jobs = []
    event, _ = search(limited(companies=["Ramp"]), Model(scripted_model))
    assert error(event).endswith("Some boards could not be reached.")
    sources.company_boards = sources.company_boards | {("ashby", "ramp"): [ats_job("Ramp", 1)]}
    event, trace = search(limited(companies=["Ramp"]), Model(scripted_model))
    assert found(event) == {"Ramp": ["Data Analyst"]}
    assert any(s.source == "ats_company_jobs" and "down" in s.error for s in trace)


@pytest.mark.parametrize("targets", [{"companies": ["Ramp"]}, {"roles": ["Data Analyst"]}])
def test_an_empty_ranking_never_falls_back(scripted_model, sources, targets) -> None:
    sources.company_boards = {("ashby", "ramp"): [ats_job("Ramp", 1)]}
    empty = JobRanking(jobs=[], companies=[])
    event, _ = search(limited(**targets), Model(scripted_model, empty))
    assert error(event).startswith("No open positions")


def test_a_failed_ranking_keeps_only_jobs_on_target(scripted_model, sources) -> None:
    sources.company_boards = {
        ("ashby", "ramp"): [
            ats_job("Ramp", 1, "Account Executive"),
            ats_job("Ramp", 2, "Senior Data Analyst"),
        ]
    }
    sources.jobs = []
    down = RuntimeError("rate limited")
    event, _ = search(limited(companies=["Ramp"]), Model(scripted_model, down))
    assert set(found(event)["Ramp"]) == {"Account Executive", "Senior Data Analyst"}
    event, _ = search(
        limited(companies=["Ramp"], roles=["Data Analyst"]), Model(scripted_model, down)
    )
    assert found(event) == {"Ramp": ["Senior Data Analyst"]}
    event, _ = search(
        limited(companies=["Ramp"], roles=["Chef"]),
        Model(scripted_model, down, plan(role_titles=["Chef"])),
    )
    assert "ranking step failed" in error(event)


def test_a_failed_ranking_drops_google_pages_nobody_checked(scripted_model, sources) -> None:
    sources.jobs = []
    sources.google = [{"title": "Working here", "url": "https://stripe.com/careers/life"}]
    request = limited(companies=["Stripe"])
    event, _ = search(request, Model(scripted_model, RuntimeError("down")))
    assert error(event).startswith("No open positions found at Stripe")


# --- the filter's order --------------------------------------------------------------


def test_soft_cuts_decide_who_goes_first_when_the_list_is_cut() -> None:
    def job(i: int, title: str = "Data Analyst", **fields: Any) -> Job:
        base = {"source": "x", "url": f"https://e.com/{i}", "company": "Ramp"}
        return Job(**({"id": f"j{i}", "title": title} | base | fields))

    jobs = [
        job(1, "Chef", location="New York, NY"),
        job(2, location="London, United Kingdom", years_required="12+ years"),
        job(3, location="Paris, France"),
        job(4, "Data Analyst II", location="New York, NY"),
    ]

    def kept(limit: int, **targets: Any) -> list[str]:
        out, counts = steps.filter_jobs(
            jobs, limited(**targets), ["Data Analyst"], "New York, NY", limit
        )
        assert counts["too_senior"] == 0
        return [j.id for j in out]

    assert kept(4, companies=["Ramp"]) == ["j4", "j1", "j3", "j2"]
    # With roles, a wanted title beats a nearer job of another kind.
    assert kept(4, companies=["Ramp"], roles=["Data Analyst"]) == ["j4", "j3", "j2", "j1"]
    assert kept(4, roles=["Data Analyst"]) == ["j4", "j1"]


# --- neither -------------------------------------------------------------------------


def test_without_targets_the_prompts_are_unchanged(scripted_model, sources) -> None:
    assert prompts.rank_jobs_prompt(7) == prompts.RANK_JOBS_PROMPT.format(max_jobs=7)
    text = prompts.plan_prompt(REQUEST.boards)
    assert text == prompts.plan_prompt(REQUEST.boards, companies=[], roles=[])
    assert "target" not in steps.format_profile(REQUEST) and "target_" not in text
    assert prompts.plan_prompt(REQUEST.boards, companies=["a"]).startswith(text + "\n")
    assert prompts.plan_prompt(REQUEST.boards, roles=["a"]).startswith(text + "\n")


def test_the_llm_must_always_answer_the_new_fields() -> None:
    assert "company_aliases" in SearchPlan.model_json_schema()["required"]
    assert "matches_role" in JobRank.model_json_schema()["required"]


def test_without_targets_an_empty_ranking_still_falls_back(scripted_model, sources) -> None:
    empty = JobRanking(jobs=[], companies=[])
    event, trace = search(REQUEST, Model(scripted_model, empty))
    assert len(found(event)) == 5
    assert not sources.called("ats_company_jobs")
