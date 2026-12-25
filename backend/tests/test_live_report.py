"""The live-run report (`tests/live/`): offline, on the state of a search with faked models."""

from pathlib import Path

import pytest
from pipeline_fakes import REQUEST

LIVE = Path(__file__).parent / "live"


@pytest.fixture
def live(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.syspath_prepend(str(LIVE))
    import report
    import run_search

    return run_search, report


def job(n: int, title: str) -> dict:
    return {"title": title, "url": f"https://example.com/{n}", "company": f"Co {n}", "source": "x"}


def test_report_shows_results_and_where_the_other_jobs_went(live):
    _, report = live
    jobs = [job(1, "Analyst | NYC"), job(2, "Ranked out"), job(3, "Filtered out")]
    state = {
        "plan": {"role_titles": ["Analyst"], "goal_terms": ["fintech"]},
        "jobs": jobs,
        "postings": jobs[:2],
        "ranked": [{"job": jobs[0], "rank": 1, "score": 90, "goal_match": 95, "reason": "Fits"}],
        "trace": [],
    }
    run = {"version": "v", "state": state, "error": "", "seconds": 3, "cost_usd": 0.04}
    page = report.render("me", "", [("demo", REQUEST.looking_for, [run])])
    assert "3 found, 2 sent to the ranker, 1 returned" in page
    assert "| 1 | 90 | 95 | - | [Analyst / NYC](<https://example.com/1>) | Co 1 |" in page
    assert "[Ranked out](<https://example.com/2>) | Co 2 | x | ranking |" in page
    assert "[Filtered out](<https://example.com/3>) | Co 3 | x | filter |" in page


def test_report_of_a_run_that_stopped(live):
    _, report = live
    run = {"version": "v", "state": {}, "error": "no key", "seconds": 1, "cost_usd": None}
    assert "**Stopped:** no key" in report.render("me", "", [("demo", "x", [run])])


def test_scenarios_are_valid_searches(live):
    run_search, _ = live
    for goal in run_search.GOALS.values():
        type(REQUEST)(background=run_search.BACKGROUND, looking_for=goal, location="")
