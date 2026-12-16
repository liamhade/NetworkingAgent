"""Regression set: real postings' requirements must reach the ranker intact.

`fixtures/requirement_postings.json` holds 61 public postings, saved on 2026-12-16 from
Greenhouse, Lever and Ashby boards (Discord, Airbnb, Stripe, Palantir, Ramp, Notion, Datadog,
Robinhood, Figma, Linear, OpenAI). `gold_min_years` is the overall experience each one
requires, labeled by hand (None: it states none, or only preferred or bonus years).

See docs/refine-enishi-search/01-structured-job-requirements/experiment-findings.md.
"""

import json
import re
from pathlib import Path

import pytest

from experience import years_required
from pipeline import steps
from pipeline.state import JobPosting

_POSTINGS = json.loads(
    (Path(__file__).parent / "fixtures" / "requirement_postings.json").read_text(encoding="utf-8")
)
_YEARS = re.compile(
    r"\b(?:\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten)\s*(?:\(\d{1,2}\)\s*)?\+?\s*(?:[-\u2013]\s*\d{1,2}\s*\+?\s*)?(?:years?|yrs?)\b",
    re.I,
)


def _ids(postings: list[dict]) -> list[str]:
    return [f"{p['company']}: {p['title'][:40]}" for p in postings]


@pytest.mark.parametrize("posting", _POSTINGS, ids=_ids(_POSTINGS))
def test_years_label_is_the_overall_requirement(posting: dict) -> None:
    label = years_required(posting["description"])
    first = re.match(r"\d+", label)
    assert (int(first.group()) if first else None) == posting["gold_min_years"], label


_STATED = [p for p in _POSTINGS if p["gold_min_years"] is not None]


@pytest.mark.parametrize("posting", _STATED, ids=_ids(_STATED))
def test_required_years_reach_the_ranking_card(posting: dict) -> None:
    excerpt = steps.posting_excerpt(posting["description"], steps.REQUIREMENTS_CHARS)
    job = JobPosting(
        id="j1", source=posting["source"], title=posting["title"], url="u", requirements=excerpt
    )
    card = json.loads(steps.job_card(job))
    assert _YEARS.search(card["requirements"]), card["requirements"]
