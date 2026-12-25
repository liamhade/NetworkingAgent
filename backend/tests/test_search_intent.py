"""What the user asked for leads the search; their background only checks requirements.

Design and measurements: PR #6. Fake LLM, no network.
"""

import json

import pytest
from pipeline_fakes import REQUEST, plan

import prompts
from pipeline import steps
from pipeline.state import BuiltinJobQuery, Job, JobPosting, JobRank, JobRanking, SearchPlan
from pipeline.steps.filter import filter_jobs
from pipeline.steps.listing_pages import is_listing_page, without_listing_pages
from pipeline.steps.plan import cap_plan
from pipeline.steps.rank import combined_score
from pipeline.steps.shortlist import goal_hits, order_jobs
from schemas import SearchRequest

BIO = SearchRequest(
    background="I am a software engineer with 1 year of Python.",
    looking_for="Bioinformatics roles in immunology",
)
TERMS = ["bioinformatics", "computational biology", "immunology"]


def job(i: int, title: str, **fields) -> Job:
    return Job(id=f"j{i}", source="s", title=title, url=f"https://x.com/{i}", **fields)


# --- the score -----------------------------------------------------------------------


def test_the_goal_weighs_more_than_the_background() -> None:
    assert combined_score(90, 60) > combined_score(60, 90)
    assert combined_score(80, 80) == 80


@pytest.mark.parametrize(
    ("goal", "fit", "score"),
    [
        (95, 40, 40),  # wanted, but asks for far more than they have
        (20, 95, 20),  # suits the background, but isn't what they asked for
        (95, 41, 73),
        (140, -5, 0),  # clamped
    ],
)
def test_neither_side_makes_up_for_a_mismatch(goal: int, fit: int, score: int) -> None:
    assert combined_score(goal, fit) == score


def verdict(i: int, goal: int, fit: int) -> JobRank:
    return JobRank(
        id=f"j{i}",
        goal_match=goal,
        background_fit=fit,
        reason="r",
        alignment="",
        years_required="",
        company="Acme",
    )


def rank(*verdicts: JobRank):
    jobs = [JobPosting(**job(i, f"Job {i}", company="Acme").model_dump()) for i in range(1, 7)]
    return steps.validate_ranking(JobRanking(jobs=list(verdicts), companies=[]), jobs, 5)


def test_off_goal_jobs_are_left_out_when_enough_others_remain() -> None:
    wanted = [verdict(1, 90, 60), verdict(2, 80, 70), verdict(3, 70, 70)]
    ranked, _, dropped = rank(*wanted, verdict(4, 30, 99))
    assert [r.job.id for r in ranked] == ["j1", "j2", "j3"]
    assert dropped == ["j4: not what the user is looking for"]
    assert (ranked[0].goal_match, ranked[0].background_fit) == (90, 60)


def test_off_goal_jobs_stay_at_the_bottom_when_little_else_was_found() -> None:
    ranked, _, _ = rank(verdict(4, 30, 99), verdict(1, 80, 60))
    assert [(r.job.id, r.score) for r in ranked] == [("j1", 72), ("j4", 30)]


def test_jobs_out_of_reach_are_left_out_when_enough_others_remain() -> None:
    wanted = [verdict(1, 90, 60), verdict(2, 80, 70), verdict(3, 70, 70)]
    _, _, dropped = rank(*wanted, verdict(4, 95, 10))
    assert dropped == ["j4: out of reach"]
    ranked, _, _ = rank(verdict(1, 90, 60), verdict(4, 95, 10))
    assert [r.job.id for r in ranked] == ["j1", "j4"]


# --- the shortlist -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("title", "hits"),
    [
        ("Bioinformatics Scientist", 2),
        ("Computational Biologist, Immunological Diseases", 4),  # both by stem
        ("Data Engineer", 0),
        ("Software Engineer, Immunology & Bioinformatics", 4),
    ],
)
def test_goal_hits(title: str, hits: int) -> None:
    assert goal_hits(job(1, title), TERMS) == hits


def test_goal_terms_count_less_outside_the_title_and_common_words_never() -> None:
    assert goal_hits(job(1, "Scientist", summary="Immunology team"), TERMS) == 1
    assert goal_hits(job(1, "Software Engineer"), ["software engineer", "data"]) == 0
    assert goal_hits(job(1, "Medical Aide"), ["AI"]) == 0
    assert goal_hits(job(1, "AI Agent Engineer"), ["AI agents"]) == 2


def test_jobs_the_user_asked_for_survive_the_cut() -> None:
    noise = [job(i, "Software Data Engineer", posted_at="2026-12-24") for i in range(1, 10)]
    wanted = job(99, "Immunology Research Associate", posted_at="2026-01-01")
    roles = ["Software Engineer", "Data Engineer"]
    kept, _ = filter_jobs([*noise, wanted], BIO, roles, "", 3, TERMS)
    assert kept[0].id == "j99"
    without, _ = filter_jobs([*noise, wanted], BIO, roles, "", 3)
    assert "j99" not in [j.id for j in without]


def test_ai_counts_in_titles_and_senior_titles_go_last_for_a_junior() -> None:
    # From a live run: "Data Engineer" was kept over "Applied AI Engineer".
    titles = ["Data Engineer", "Lead AI Engineer", "Applied AI Engineer"]
    jobs = [job(i, title) for i, title in enumerate(titles)]
    roles, terms = ["AI Engineer", "Data Engineer"], ["AI agents", "data engineering"]
    junior = [j.title for j in order_jobs(jobs, roles, terms, years=1)]
    assert junior == ["Applied AI Engineer", "Data Engineer", "Lead AI Engineer"]
    assert [j.title for j in order_jobs(jobs, roles, terms, years=8)][-1] == "Data Engineer"


@pytest.mark.parametrize(
    ("url", "title", "listing"),
    [
        ("https://www.indeed.com/q-museum-educator-jobs.html", "Museum educator jobs", True),
        ("https://www.indeed.com/viewjob?jk=1", "Museum Educator", False),
        ("https://www.ziprecruiter.com/Jobs/Science-Museum/--in-New-York", "Science", True),
        ("https://www.ziprecruiter.com/c/AMNH/Job/Educator/-in-New-York?jid=1", "Educator", False),
        ("https://www.linkedin.com/jobs/museum-educator-jobs-new-york", "Museum Educator", True),
        ("https://www.linkedin.com/jobs/view/123", "Museum Educator", False),
        ("https://jobs.example.com/x", "Now Hiring: 700 Science Museum Educator Jobs", True),
        ("https://amnh.org/careers/12", "Life Science Educator", False),
    ],
)
def test_listing_pages_from_google(url: str, title: str, listing: bool) -> None:
    page = Job(id="j1", source="google_search", title=title, url=url)
    assert is_listing_page(page) is listing
    assert not is_listing_page(page.model_copy(update={"source": "builtin_jobs"}))
    assert without_listing_pages([page]) == [page]  # nothing else was found


# --- what the LLM is told ------------------------------------------------------------


def test_the_goal_comes_before_the_background() -> None:
    text = steps.format_profile(REQUEST)
    assert text.index("<looking_for>") < text.index("<background>")


def test_the_plan_is_about_the_goal_and_keeps_its_terms() -> None:
    text = prompts.plan_prompt(REQUEST.boards)
    assert "<looking_for> decides WHAT to search for" in text
    assert "fit their background and goals" not in text
    assert "goal_terms" in SearchPlan.model_json_schema()["required"]
    terms = [" LLM ", "", *(f"t{i}" for i in range(20))]
    capped = cap_plan(plan(goal_terms=terms), REQUEST)
    assert capped.goal_terms[0] == "LLM" and len(capped.goal_terms) == 8


def board_query(search: str, category: str | None = None) -> BuiltinJobQuery:
    return BuiltinJobQuery(
        search=search, category=category, experience_levels=[], remote_preferences=[]
    )


@pytest.mark.parametrize(
    ("search", "category", "kept"),
    [
        ("bioinformatics", "data-analytics", False),  # hid most bioinformatics jobs live
        ("product manager", "product-management", True),  # finds other work without it
        ("software engineer", "engineering", True),
    ],
)
def test_a_board_category_stays_only_when_it_fits_the_phrase(search, category, kept) -> None:
    planned = plan(role_titles=[search], builtin_jobs=[board_query(search, category)])
    query = cap_plan(planned, REQUEST).builtin_jobs[0]
    assert (query.category is not None) is kept


def test_a_beginner_never_searches_every_level() -> None:
    planned = plan(seniority="entry level", builtin_jobs=[board_query("biologist")])
    assert cap_plan(planned, REQUEST).builtin_jobs[0].experience_levels == ["entry-level", "junior"]
    senior = planned.model_copy(update={"seniority": "senior"})
    assert cap_plan(senior, REQUEST).builtin_jobs[0].experience_levels == []


def test_every_planned_title_gets_a_board_search() -> None:
    titles = ["Product Manager", "Associate Product Manager"]
    one = plan(role_titles=titles, builtin_jobs=[board_query("product manager")])
    searches = [q.search for q in cap_plan(one, REQUEST).builtin_jobs]
    assert searches == ["product manager", "Associate Product Manager"]
    bio = plan(
        role_titles=["Bioinformatics Scientist", "Computational Biologist"],
        builtin_jobs=[board_query("bioinformatics")],
    )
    assert cap_plan(bio, REQUEST).builtin_jobs[1].search == "Computational Biologist"
    none = plan(role_titles=titles, builtin_jobs=[])
    assert cap_plan(none, REQUEST).builtin_jobs == []  # the plan skipped this board


def test_the_ranker_must_score_goal_and_background_apart() -> None:
    required = JobRank.model_json_schema()["required"]
    assert {"goal_match", "background_fit"} <= set(required)
    text = prompts.rank_jobs_prompt()
    assert "- goal_match:" in text and "hard limit on background_fit" in text


def test_cards_say_what_the_employer_does() -> None:
    base = job(1, "Data Engineer", company="Acme").model_dump()
    described = JobPosting.model_validate(
        base
        | {"description": "Acme maps the immune system. " * 30, "requirements": "Requirements: SQL"}
    )
    card = json.loads(steps.job_card(described))
    assert card["about"].startswith("Acme maps the immune system") and len(card["about"]) <= 220
    # Nothing is repeated when the text opens with the requirements.
    same = JobPosting.model_validate(
        base | {"description": "Requirements: SQL", "requirements": "Requirements: SQL"}
    )
    assert "about" not in json.loads(steps.job_card(same))
