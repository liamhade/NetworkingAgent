"""`experience.years_required` and how it reaches the ranking step's job table."""

import pytest

import tools
from ats.ashby import Ashby
from ats.lever import Lever
from experience import years_required
from pipeline import steps
from pipeline.state import JobPosting


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("5+ years of experience building backend systems", "5+ years"),
        ("3-5 years experience", "3-5 years"),
        ("3 to 5 years of relevant experience", "3-5 years"),
        ("7–10 yrs", "7-10 years"),
        ("Minimum of two years of professional experience", "2+ years"),
        ("You have 4 years of hands-on product management experience", "4+ years"),
        ("at least 1 year of specialized experience", "1+ year"),
        ("0 - 1 year", "0-1 years"),
        # The largest required minimum wins: smaller numbers are parts of it.
        ("2+ years Python; 5+ years overall", "5+ years"),
        ("8+ years in legal operations, including 4+ years managing teams.", "8+ years"),
        ("- 3+ years leading a team\n- 9+ years of experience in customer support", "9+ years"),
        ("Minimum 5 years of sales\nMinimum 3 years of experience leading teams", "5+ years"),
        # Preferred years are not requirements.
        ("6+ years of sales. Preferred: 8+ years of travel industry experience.", "6+ years"),
        ("## Requirements\n- 3+ years of Go\n## Nice to have\n- 7+ years of Rust", "3+ years"),
        ("**Bonus points**\n- 10+ years of management experience", ""),
        ("Experience: 5+ years of Python", "5+ years"),
        # Not requirements.
        ("We have been building for 40 years", ""),
        ("Join us for a 2 year rotational program", ""),
        ("New grads welcome", ""),
        ("", ""),
    ],
)
def test_years_required(text: str, expected: str) -> None:
    assert years_required(text) == expected


def test_lever_reads_years_from_description_and_lists() -> None:
    raw = {
        "id": "a1",
        "text": "Data Analyst",
        "hostedUrl": "https://jobs.lever.co/acme/a1",
        "descriptionPlain": "Join our team.",
        "lists": [{"text": "Requirements", "content": "<li>3+ years of SQL experience</li>"}],
    }
    job = Lever()._job("acme", "Acme", raw)
    assert job is not None and job.years_required == "3+ years"


def test_lever_ignores_preferred_lists() -> None:
    raw = {
        "id": "a2",
        "text": "Engineer",
        "hostedUrl": "https://jobs.lever.co/acme/a2",
        "descriptionPlain": "Join our team.",
        "lists": [
            {"text": "Requirements", "content": "<li>2+ years of Go</li><li>3+ years of SQL</li>"},
            {"text": "Preferred", "content": "<li>8+ years of Rust</li>"},
        ],
    }
    job = Lever()._job("acme", "Acme", raw)
    assert job is not None and job.years_required == "3+ years"


def test_ashby_reads_years_from_description() -> None:
    raw = {"id": "b2", "title": "Engineer", "descriptionPlain": "5+ years of Go experience."}
    job = Ashby()._job("acme", "Acme", raw)
    assert job is not None and job.years_required == "5+ years"


def test_years_and_level_reach_the_job_card() -> None:
    builtin = steps._job_from(
        "builtin_jobs",
        {
            "title": "Analyst",
            "url": "u1",
            "experience_level": "Senior",
            "years_required": "6+ years",
        },
    )
    google = steps._job_from(
        "google_search",
        {"title": "Junior Analyst", "url": "u2", "snippet": "1-2 years of experience required"},
    )
    builtin.id, google.id = "j1", "j2"
    cards = [steps.job_card(JobPosting(**job.model_dump())) for job in (builtin, google)]
    assert '"level": "Senior"' in cards[0]
    assert '"years_required": "6+ years"' in cards[0]
    assert '"years_required": "1-2 years"' in cards[1]


def test_conservation_experience_becomes_years(monkeypatch: pytest.MonkeyPatch) -> None:
    class Posting:
        title, url, organization, location = "Tech", "u", "Org", "CO"
        job_type, salary, deadline, posted = "Seasonal", None, None, None
        experience = "0 - 1 year"

    monkeypatch.setattr(tools.conservation_api, "get_jobs", lambda *_: [Posting()])
    (job,) = tools.conservation_jobs(None)  # ty: ignore[invalid-argument-type]
    assert job["years_required"] == "0-1 years"
