"""Google results that are a job site's list of search results, not one posting."""

import re
from urllib.parse import urlsplit

from pipeline.state import Job

_LISTING_PATHS = {
    "indeed.com": r"^/(q-|jobs\b|browsejobs|m/jobs)",
    "ziprecruiter.com": r"^/jobs/[^/]+(/(--)?in-|/?$)",
    "linkedin.com": r"^/jobs/(?!view/)",
    "simplyhired.com": r"^/(search|q-)|-jobs\.html$",
    "glassdoor.com": r"^/job/|srch_",
}
"""Paths of result lists on the sites that hold them; a single posting has another path."""
_LISTING_TITLE = re.compile(
    r"\(now hiring\)|\bnow hiring:? \d|^[\d,]+\+? .*\bjobs\b|\([\d,]+\+? (new|open roles|jobs)\b",
    re.I,
)


def is_listing_page(job: Job) -> bool:
    if job.source != "google_search":
        return False
    url = urlsplit(job.url.lower())
    host = url.netloc.removeprefix("www.")
    for site, path in _LISTING_PATHS.items():
        if (host == site or host.endswith("." + site)) and re.search(path, url.path):
            return True
    return bool(_LISTING_TITLE.search(job.title))


def without_listing_pages(jobs: list[Job]) -> list[Job]:
    """The jobs that are single postings; all of them if nothing else was found."""
    return [j for j in jobs if not is_listing_page(j)] or jobs
