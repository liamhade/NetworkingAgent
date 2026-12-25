"""The order jobs are kept in when a search finds more than the ranker reads."""

import re

from pipeline.state import Job

_TERM = re.compile(r"[a-z0-9+#]+")
_COMMON_TITLE_WORDS = {
    "analyst", "associate", "data", "developer", "engineer", "engineering", "junior", "lead",
    "manager", "officer", "scientist", "senior", "software", "specialist", "staff",
}  # fmt: skip
"""Title words shared by unrelated jobs: alone they don't show that a job is what was asked."""
_FILLER = {"a", "an", "and", "at", "for", "in", "of", "on", "or", "the", "to", "with"}
_SENIOR_TITLE = re.compile(
    r"\b(senior|sr|staff|principal|lead|director|head|vp|vice president|chief)\b", re.I
)
SENIOR_TITLE_YEARS = 3
"""With fewer years than this, titles such as "Senior" or "Lead" are out of reach."""


def _stem(word: str) -> str:
    """Crude stem, matched as a prefix: "agents" -> "agent", "immunology" -> "immunolog"
    (also "immunological"), "engineering" -> "engineer"."""
    if len(word) > 6 and word.endswith("ing"):
        return word[:-3]
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word[:-1] if len(word) > 6 and word.endswith("y") else word


def _has(stem: str, words: list[str]) -> bool:
    # Short words must match whole ("ai" is not the start of "aid"), plurals aside.
    return any(
        w == stem or w == stem + "s" or (len(stem) > 3 and w.startswith(stem)) for w in words
    )


def _distinctive(text: str) -> list[str]:
    """The words of `text` that aren't in every other job title."""
    return [w for w in _TERM.findall(text.lower()) if w not in _COMMON_TITLE_WORDS | _FILLER]


def is_generic(phrase: str) -> bool:
    """True for "software engineer", False for "bioinformatics" or "AI engineer"."""
    return not _distinctive(phrase)


def goal_hits(job: Job, goal_terms: list[str]) -> int:
    """How strongly the listing shows what the user asked for: 2 for every goal term in the
    title; 1 for one in the company, summary or level, or for a term whose distinctive word is
    in the title ("Applied AI Engineer" for "AI agents"). Terms made only of common title
    words are ignored."""
    title = _TERM.findall(job.title.lower())
    rest = _TERM.findall(f"{job.company} {job.summary} {job.level}".lower())
    hits = 0
    for term in dict.fromkeys(t.lower() for t in goal_terms):
        words = _TERM.findall(term)
        distinctive = [_stem(w) for w in _distinctive(term)]
        if not distinctive:
            continue
        stems = [_stem(w) for w in words]
        if all(_has(s, title) for s in stems):
            hits += 2
        elif all(_has(s, title + rest) for s in stems) or any(_has(s, title) for s in distinctive):
            hits += 1
    return hits


def out_of_reach(job: Job, years: int | None) -> bool:
    """A senior title for someone early in their career. Boards label many of these "Entry
    level", so the title is the better sign."""
    return (
        years is not None and years < SENIOR_TITLE_YEARS and bool(_SENIOR_TITLE.search(job.title))
    )


def order_jobs(
    jobs: list[Job], role_titles: list[str], goal_terms: list[str], years: int | None = None
) -> list[Job]:
    """The jobs that show the most of what the user asked for first, then the best title match
    to the planned roles, then the most recent. Titles out of reach go last."""
    words = {w for t in role_titles for w in _TERM.findall(t.lower())} - _FILLER
    by_date = sorted(jobs, key=lambda j: j.posted_at, reverse=True)

    def closeness(job: Job) -> tuple[bool, int, int]:
        overlap = len(words & set(_TERM.findall(job.title.lower())))
        return out_of_reach(job, years), -goal_hits(job, goal_terms), -overlap

    return sorted(by_date, key=closeness)
