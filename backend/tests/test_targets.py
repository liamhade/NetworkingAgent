"""Company and role matching (`pipeline.targets`), and the ATS lookup by company name."""

import pytest
import requests

import ats
import tools
from pipeline.state import Job
from pipeline.targets import (
    CompanyMatcher,
    is_job_list,
    is_landing_page,
    nothing_found,
    slugs,
    title_matches,
    title_overlap,
)
from schemas import SearchRequest


def matcher(*companies: str, **aliases: list[str]) -> CompanyMatcher:
    return CompanyMatcher({c: aliases.get(c, []) for c in companies})


@pytest.mark.parametrize(
    ("wanted", "name"),
    [
        ("Stripe", "stripe"),
        ("Stripe", "Stripe, Inc."),
        ("Meta", "Meta Platforms, Inc."),
        ("Uber", "Uber Technologies"),
        ("Door Dash", "DoorDash"),
        ("DoorDash USA", "Door Dash"),
        ("Nestlé", "Nestle"),
        ("The Trade Desk", "Trade Desk"),
        ("Notion", "Notion HQ"),
        ("The Company", "Company"),
    ],
)
def test_names_of_one_company_match(wanted: str, name: str) -> None:
    assert matcher(wanted).match(name) == wanted


@pytest.mark.parametrize(
    ("wanted", "name"),
    [
        ("Apple", "Apple Bank"),
        ("Meta", "Metabase"),
        ("Ramp", "Rampart"),
        ("Ramp", ""),
        ("Ramp", "!!!"),
        ("!!!", ""),
        ("!!!", "Ramp"),
    ],
)
def test_other_companies_do_not(wanted: str, name: str) -> None:
    assert matcher(wanted).match(name) is None


def test_aliases_match_as_the_users_company() -> None:
    m = matcher("Google", "Meta", Google=["Alphabet", "Meta", "Waymo"], Meta=["Facebook"])
    assert m.match("Alphabet Inc.") == "Google"
    assert m.match("Facebook") == "Meta"
    assert m.match("Meta") == "Meta"  # A typed name beats another company's alias.
    assert m.match("Waymo") is None  # Over the two aliases allowed.


def test_repeats_of_a_company_count_once() -> None:
    assert matcher("Stripe", "Stripe, Inc.", "Ramp").companies == ["Stripe", "Ramp"]


@pytest.mark.parametrize(
    ("url", "company"),
    [
        ("https://jobs.ashbyhq.com/ramp/5c1a1d2e-0000-4000-8000-000000000000", "Ramp"),
        ("https://stripe.com/jobs/listing/analyst/123", "Stripe"),
        ("https://careers.stripe.com/123", "Stripe"),
        ("https://careers.datadoghq.com/detail/7194969/", "Datadog"),
        ("https://jobs.stripe.co.uk/123", "Stripe"),
        ("https://stripe.wd5.myworkdayjobs.com/en-US/jobs/job/Analyst_R1", "Stripe"),
        ("https://job-boards.greenhouse.io/rampart/jobs/123", None),
        ("https://www.linkedin.com/jobs/view/123", None),
        ("https://www.indeed.com/viewjob?jk=1", None),
        ("https://www.google.com/goto?url=x", None),
        ("https://apply.workable.com/j/ABC", None),
        ("https://stripe.example.com/jobs/1", None),
        ("not a url", None),
        ("https://[bad", None),
    ],
)
def test_urls_belong_to_the_site_or_board_owner(url: str, company: str | None) -> None:
    assert matcher("Ramp", "Stripe", "Datadog", "Example Co").match_url(url) == (
        "Example Co" if "example.com" in url else company
    )


def test_job_sites_never_match_by_host() -> None:
    m = matcher("LinkedIn", "Indeed", "Google")
    assert m.match_url("https://www.linkedin.com/jobs/view/123") is None
    assert m.match_url("https://www.indeed.com/viewjob?jk=1") is None


def test_a_name_is_mentioned_only_as_whole_words() -> None:
    m = matcher("Ramp", "Door Dash")
    assert m.mentioned("Ramp hiring Data Analyst in New York | LinkedIn") == "Ramp"
    assert m.mentioned("Data Analyst - DoorDash") == "Door Dash"
    assert m.mentioned("Rampart Data Analyst") is None


def test_slugs_are_compact_then_hyphenated_and_capped() -> None:
    assert slugs(["Ramp"]) == ["ramp"]
    assert slugs(["Door Dash, Inc."]) == ["doordash", "door-dash", "doordashinc", "door-dash-inc"]
    assert slugs(["Hugging Face", "HF"]) == ["huggingface", "hf", "hugging-face"]
    assert slugs(["The Trade Desk"])[:3] == ["thetradedesk", "the-trade-desk", "tradedesk"]
    assert slugs(["!!!"]) == []


@pytest.mark.parametrize(
    ("url", "landing"),
    [
        ("https://ramp.com/careers", True),
        ("https://ramp.com/", True),
        ("https://jobs.ashbyhq.com/ramp", True),
        ("https://www.linkedin.com/jobs/ramp-jobs", True),
        ("https://jobs.ashbyhq.com/ramp/5c1a1d2e-0000-4000-8000-000000000000", False),
        ("https://stripe.com/jobs/search?gh_jid=7194969", False),
        ("https://stripe.com/jobs/listing/data-analyst/123", False),
        ("https://www.linkedin.com/jobs/view/123", False),
    ],
)
def test_pages_that_list_jobs_are_not_postings(url: str, landing: bool) -> None:
    assert is_landing_page(url) is landing


@pytest.mark.parametrize(
    ("title", "is_list"),
    [
        ("$70k-$136k Apple Data Analyst Jobs Washington, DC Hiring Now", True),
        ("60 Jpmorgan Chase & Co Data Analyst Jobs Hiring Near You", True),
        ("Now Hiring: 25 Apple Data Analyst Jobs", True),
        ("Business Data Analyst - Jobs at Apple", False),
        ("Ramp hiring Data Analyst in New York | LinkedIn", False),
        ("2027 New Grad Data Analyst", False),
    ],
)
def test_titles_of_job_lists(title: str, is_list: bool) -> None:
    assert is_job_list(title) is is_list


def job(title: str) -> Job:
    return Job(id="j1", source="x", title=title, url="https://example.com/1")


def test_title_matching_needs_every_word_of_one_role() -> None:
    roles = ["Senior Data Analyst", "You will build dashboards and own reporting for finance"]
    assert title_matches(job("Data Analyst II, Risk"), roles)
    assert title_matches(job("Data Analysts"), roles)
    assert not title_matches(job("Data Engineer"), roles)
    assert not title_matches(job("Data Analyst"), [])
    assert title_overlap("Data Engineer", roles) == 0.5


def request(**targets) -> SearchRequest:
    return SearchRequest(background="a", looking_for="b", **targets)


def test_nothing_found_names_the_limits() -> None:
    both = nothing_found(request(companies=["Stripe", "Ramp"], roles=["Data Analyst"]))
    assert both == (
        'No open positions similar to "Data Analyst" found at Stripe or Ramp on the boards '
        "searched. Turn on more search boards or check the spelling."
    )
    assert nothing_found(request(companies=["Ramp"])).startswith(
        "No open positions found at Ramp on the boards searched."
    )
    long_role = nothing_found(request(roles=["x" * 500, "Analyst"]))
    assert len(long_role) < 250 and '"Analyst"' in long_role


# --- tools.ats_company_jobs ----------------------------------------------------------


def http_error(code: int) -> requests.HTTPError:
    response = requests.Response()
    response.status_code = code
    return requests.HTTPError(f"HTTP {code}", response=response)


def boards(monkeypatch: pytest.MonkeyPatch, found: dict[str, list[str] | Exception]) -> list[str]:
    """Fake Greenhouse: slug -> the employer named on each posting, or an error."""
    asked: list[str] = []

    def list_jobs(slug: str) -> list[ats.AtsJob]:
        asked.append(slug)
        result = found.get(slug, http_error(404))
        if isinstance(result, Exception):
            raise result
        return [
            ats.AtsJob(
                provider="greenhouse",
                board=slug,
                id=str(i),
                title=f"Analyst {i}",
                url=f"https://example.com/{i}",
                company=company,
                posted="2026-01-02",
            )
            for i, company in enumerate(result)
        ]

    monkeypatch.setattr(ats.get_provider("greenhouse"), "list_jobs", list_jobs)
    return asked


def find(*tried: str) -> list[dict]:
    return tools.ats_company_jobs("greenhouse", list(tried), lambda name: name == "Acme")


def test_unknown_slugs_are_not_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    asked = boards(monkeypatch, {})
    assert find("acme", "acme-inc") == []
    assert asked == ["acme", "acme-inc"]


def test_the_first_board_of_the_company_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    asked = boards(
        monkeypatch, {"acme": ["Acme Bank"], "acme-inc": ["Acme", "Acme"], "acmehq": ["Acme"]}
    )
    jobs = find("acme", "acme-inc", "acmehq")
    assert [j["company"] for j in jobs] == ["Acme", "Acme"]
    assert jobs[0]["posted_at"] == "2026-01-02" and "acme-inc" in jobs[0]["company_url"]
    assert asked == ["acme", "acme-inc"]


def test_other_failures_are_raised_unless_a_later_slug_works(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    boards(monkeypatch, {"acme": http_error(500), "acme-inc": ["Acme"]})
    assert len(find("acme", "acme-inc")) == 1
    with pytest.raises(requests.HTTPError):
        find("acme", "nobody")
