"""Fake job sources, LinkedIn search and LLM answers for pipeline tests (no network)."""

import re
from typing import Any

import pytest

import postings
import tools
from boards import catalog
from pipeline.state import (
    BuiltinJobQuery,
    CompanyKeywords,
    CompanyNotes,
    CompileNotes,
    JobRank,
    JobRanking,
    PeopleNotes,
    SearchPlan,
)
from read_page import PageResult
from schemas import CompanyResult, JobResult, PersonResult, SearchRequest, SearchResults

REQUEST = SearchRequest(
    background="I am a data analyst with 3 years of SQL and Python.",
    location="New York, NY",
    looking_for="Senior data analyst roles in fintech",
    # Every board on (the shipped defaults are narrower), so pipeline tests cover them all.
    boards={b.id: {"enabled": True} for b in catalog()},
)

COMPANIES = ["Ramp", "Notion", "Datadog", "Etsy", "Plaid"]


def job_url(i: int) -> str:
    return f"https://www.builtinnyc.com/job/{i}"


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "anyone"


def profile(company: str, keywords: str, i: int = 0, at_company: bool = True) -> dict[str, Any]:
    name = f"{company} {slug(keywords).title()} {i}"
    return {
        "name": name,
        "headline": f"Works at {company}",
        "title": keywords.title() or "Staff",
        "company": company if at_company else "Elsewhere",
        "at_company": at_company,
        "location": "New York",
        "url": f"https://www.linkedin.com/in/{slug(company)}-{slug(keywords)}-{i}",
        "snippet": "",
    }


def alumnus(company: str, school: str, i: int = 0, mentions: bool = True) -> dict[str, Any]:
    """A current employee found by a school search; `mentions`: the school is on the result."""
    person = profile(company, f"{school} alumni", i)
    person["snippet"] = f"{school} graduate. Works at {company}." if mentions else ""
    return person


def plan(**changes: Any) -> SearchPlan:
    base = SearchPlan(
        role_titles=["Data Analyst", "Analytics Engineer"],
        seniority="mid level",
        industries=["fintech"],
        location="New York, NY",
        people_location="New York",
        builtin_jobs=[
            BuiltinJobQuery(
                search="data analyst", category=None, experience_levels=[], remote_preferences=[]
            )
        ],
        builtin_companies=[],
        conservation_jobs=[],
        usajobs=[],
        ats_jobs=[],
        google_queries=[],
    )
    return base.model_copy(update=changes)


def ranking(*companies: tuple[str, int, list[tuple[str, int]]]) -> JobRanking:
    """`("Ramp", 90, [("j1", 80)])`, ... -> JobRanking: one JobRank per `(id, score)` (the
    company's own score is unused: jobs are ranked, not companies) and one keyword entry per
    company (keywords: "data manager")."""
    return JobRanking(
        jobs=[
            JobRank(
                id=i,
                goal_match=s,
                background_fit=s,
                reason=f"{i} fits.",
                alignment=f"You fit {i}.",
                years_required="",
                company=name,
            )
            for name, _, jobs in companies
            for i, s in jobs
        ],
        companies=[
            CompanyKeywords(company=name, people_keywords=["data manager"])
            for name, _, _ in companies
        ],
    )


DEFAULT_RANKING = ranking(
    *[(c, 90 - 10 * i, [(f"j{i + 1}", 90 - 10 * i)]) for i, c in enumerate(COMPANIES)]
)


def compiled(found: dict[str, list[dict]] | None = None) -> SearchResults:
    """What a well-behaved compile step writes for the default fakes: every company, its
    job, and the people `found` there (by company name)."""
    found = found or {}
    return SearchResults(
        summary="Fintech data roles in NYC.",
        companies=[
            CompanyResult(
                name=c,
                url=f"https://www.builtinnyc.com/company/{slug(c)}",
                description=f"{c} is a company.",
                alignment="You fit.",
                jobs=[
                    JobResult(
                        title=f"Data Analyst at {c}",
                        url=job_url(i + 1),
                        location="New York, NY",
                        salary="",
                        alignment="Matches your SQL.",
                    )
                ],
                people=[
                    PersonResult(
                        name=p["name"],
                        title=p["title"],
                        profile_url=p["url"],
                        alignment="You both do data.",
                        connect_message=f"Hi {p['name'].split()[0]}, would love to connect.",
                    )
                    for p in found.get(c, [])
                ],
            )
            for i, c in enumerate(COMPANIES)
        ],
    )


def notes(found: dict[str, list[dict]] | None = None) -> CompileNotes:
    """What a well-behaved compile step writes for the default fakes: a description for
    every company and notes for the people `found` there (by company name)."""
    found = found or {}
    return CompileNotes(
        companies=[
            CompanyNotes(
                name=c,
                description=f"{c} is a company.",
                people=[
                    PersonResult(
                        name=p["name"],
                        title=p["title"],
                        profile_url=p["url"],
                        alignment="You both do data.",
                        connect_message=f"Hi {p['name'].split()[0]}, would love to connect.",
                    )
                    for p in found.get(c, [])
                ],
            )
            for c in COMPANIES
        ]
    )


def notes_for(people: list[dict]) -> PeopleNotes:
    return PeopleNotes(
        people=[
            PersonResult(
                name=p["name"],
                title=p["title"],
                profile_url=p["url"],
                alignment="You share a data background.",
                connect_message="Hi, would love to connect about your team.",
            )
            for p in people
        ]
    )


class FakeSources:
    """Patches the `tools` source functions. Records every call.

    `jobs`: BuiltIn jobs returned for every query (default: one job per company).
    `usajobs`: jobs (or an Exception) returned by `tools.usajobs_jobs`.
    `people`: `{(company, keywords): list[profile] | Exception}`; anything else returns
    `default_people` profiles (all current employees).
    `ats_boards`: boards (or an Exception) for ATS board searches; each provider's search
    returns the boards whose `provider` is its own.
    `ats_board_jobs`: `{slug: list[job] | Exception}` for `ats_jobs`; missing slugs give [].
    `company_boards`: `{(provider, slug): list[job] | Exception}` for `ats_company_jobs`.
    """

    def __init__(self, monkeypatch: pytest.MonkeyPatch, default_people: int = 3) -> None:
        self.asked: list[tuple[str, str]] = []
        """For tests that record which (company, keywords) searches ran."""
        self.jobs: list[dict] | Exception = [
            {
                "title": f"Data Analyst at {c}",
                "url": job_url(i + 1),
                "company": c,
                "company_url": f"https://www.builtinnyc.com/company/{slug(c)}",
                "location": "New York, NY",
                "salary": "100K-120K",
                "summary": "SQL and Python.",
            }
            for i, c in enumerate(COMPANIES)
        ]
        self.usajobs: list[dict] | Exception = []
        self.google: list[dict] | Exception = []
        self.people: dict[tuple[str, str], list[dict] | Exception] = {}
        self.default_people = default_people
        self.school_calls: list[tuple[str, str, str, str]] = []
        self.school_people: dict[tuple[str, str, str], list[dict] | Exception] = {}
        self.calls: list[tuple[str, Any]] = []
        self.people_calls: list[tuple[str, str, str]] = []
        self.ats_boards: list[dict] | Exception = []
        self.ats_board_jobs: dict[str, list[dict] | Exception] = {}
        for name in (
            "builtin_jobs",
            "builtin_companies",
            "conservation_jobs",
            "usajobs_jobs",
            "google_search",
        ):
            monkeypatch.setattr(tools, name, self._source(name))
        monkeypatch.setattr(tools, "linkedin_people", self.linkedin_people)
        monkeypatch.setattr(tools, "read_page", self.read_page)
        # Every posting is read through the fake `read_page`, never a site parser.
        monkeypatch.setattr(postings, "reader_for", lambda url: None)
        monkeypatch.setattr(tools, "ats_boards", self.fake_ats_boards)
        monkeypatch.setattr(tools, "ats_jobs", self.fake_ats_jobs)
        self.company_boards: dict[tuple[str, str], list[dict] | Exception] = {}
        monkeypatch.setattr(tools, "ats_company_jobs", self.fake_ats_company_jobs)

    def _source(self, name: str):
        def run(arg: Any, n: int = 15) -> list[dict]:
            self.calls.append((name, arg))
            result = {
                "builtin_jobs": self.jobs,
                "usajobs_jobs": self.usajobs,
                "google_search": self.google,
            }.get(name, [])
            if isinstance(result, Exception):
                raise result
            return result

        return run

    def found(self, company: str, keywords: str) -> list[dict]:
        result = self.people.get((company, keywords))
        if result is None:
            return [profile(company, keywords, i) for i in range(self.default_people)]
        if isinstance(result, Exception):
            raise result
        return result

    def linkedin_people(
        self, company: str, keywords: str, location: str = "", n: int = 5, school: str = ""
    ):
        if school:
            # `school_people[(company, keywords, location)]`; no entry: nobody found.
            self.school_calls.append((company, keywords, location, school))
            result = self.school_people.get((company, keywords, location), [])
            if isinstance(result, Exception):
                raise result
            return result
        self.people_calls.append((company, keywords, location))
        return self.found(company, keywords)

    def read_page(self, url: str, max_chars: int = 12_000) -> PageResult:
        self.calls.append(("read_page", url))
        return PageResult(url=url, final_url=url, method="static", markdown=f"Posting {url}")

    def fake_ats_boards(self, provider: str, keywords: str, location: str = "") -> list[dict]:
        self.calls.append(("ats_boards", (provider, keywords, location)))
        if isinstance(self.ats_boards, Exception):
            raise self.ats_boards
        return [b for b in self.ats_boards if b["provider"] == provider]

    def fake_ats_jobs(
        self,
        provider: str,
        board: str,
        keywords: str,
        location: str = "",
        job_ids: list[str] | None = None,
        n: int = 4,
    ) -> list[dict]:
        self.calls.append(("ats_jobs", (provider, board, keywords, location, job_ids, n)))
        result = self.ats_board_jobs.get(board, [])
        if isinstance(result, Exception):
            raise result
        return result[:n]

    def fake_ats_company_jobs(self, provider: str, slugs: list[str], is_company) -> list[dict]:
        self.calls.append(("ats_company_jobs", (provider, tuple(slugs))))
        for board in slugs:
            result = self.company_boards.get((provider, board), [])
            if isinstance(result, Exception):
                raise result
            if own := [j for j in result if is_company(j["company"])]:
                return own
        return []

    def called(self, name: str) -> list[Any]:
        return [arg for source, arg in self.calls if source == name]


def ats_board(slug: str, *job_ids: str, provider: str = "greenhouse") -> dict[str, Any]:
    return {"provider": provider, "slug": slug, "job_ids": list(job_ids)}


def ats_job(company: str, i: int, title: str = "Data Analyst") -> dict[str, Any]:
    """A job dict as `tools.ats_jobs` returns it."""
    board = slug(company)
    return {
        "title": title,
        "url": f"https://job-boards.greenhouse.io/{board}/jobs/{i}",
        "company": company,
        "company_url": f"https://job-boards.greenhouse.io/{board}",
        "location": "New York, NY",
        "summary": "Greenhouse · posted 2026-11-01",
    }
