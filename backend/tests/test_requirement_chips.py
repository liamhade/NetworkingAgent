"""`requirements.requirement_chips`: the degree and clearance chips on a job card."""

import pytest

from pipeline.state import JobPosting, RankedJob
from pipeline.steps.compile import job_result
from requirements import MAX_CHIPS, requirement_chips


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("- Bachelor's degree in Computer Science", ["Bachelor's"]),
        ("* BS or MS in Statistics", ["Bachelor's"]),
        (
            "- Bachelor's degree in CS or related field, or equivalent experience",
            ["Bachelor's or equiv."],
        ),
        ("- 5+ years and a Master's degree/PhD in a quantitative field", ["Master's"]),
        ("- You hold a PhD in ML, or have equivalent experience", ["PhD or equiv."]),
        ("* JD and 3+ years of legal practice", ["JD"]),
        ("- Bachelor's Degree (or foreign equivalent) in CS", ["Bachelor's"]),
        ("- Active TS/SCI clearance", ["TS/SCI clearance"]),
        (
            "- Must hold an active Secret clearance\n- BA in Economics",
            ["Bachelor's", "Secret clearance"],
        ),
        # Not hard requirements.
        ("## Nice to Haves\n* Bachelor's degree from an accredited university", []),
        ("Preferred: Master's degree in Finance", []),
        ("- Legal complexities (JD not required)", []),
        ("- 5+ years of industry experience, inclusive MS or PhD in relevant fields", []),
        ("- Active security clearance or eligibility and willingness to obtain one", []),
        ("- Advanced MS Excel skills", []),
        ("- Partner with the BA team on reporting", []),
        ("Currently enrolled in a degree-seeking program", []),
        ("", []),
    ],
)
def test_requirement_chips(text: str, expected: list[str]) -> None:
    assert requirement_chips(text) == expected


def test_chips_never_exceed_the_limit() -> None:
    text = "- PhD in Physics\n- Active TS/SCI clearance\n- JD"
    assert len(requirement_chips(text)) <= MAX_CHIPS


def test_job_result_carries_the_chips() -> None:
    job = JobPosting(
        id="j1",
        source="greenhouse",
        title="Engineer",
        url="u",
        description="## Requirements\n- Bachelor's degree in CS\n- 3+ years of Go",
    )
    result = job_result(RankedJob(job=job, rank=1, score=80))
    assert result.requirements == ["Bachelor's"]
