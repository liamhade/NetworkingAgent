"""Reading posting pages in parallel, and cutting out the requirements."""

import logging
import re
from concurrent.futures import ThreadPoolExecutor, wait
from typing import Any, TypeVar

from pydantic import BaseModel

import config
import tools
from pipeline.steps.common import call, short
from schemas import (
    TraceStep,
)

log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


# ---------------------------------------------------------------------- page reads

PAGE_READERS = 6
"""Postings read at once (plain HTTP for most boards, so they can run side by side)."""
page_pool = ThreadPoolExecutor(max_workers=PAGE_READERS, thread_name_prefix="read-page")


def read_pages(
    step: str, urls: list[str], max_chars: int
) -> tuple[dict[str, str], list[TraceStep]]:
    """`read_page` on every URL in parallel, waiting at most `config.READ_TIMEOUT_S` in all.

    Returns the Markdown of the pages read in time and one trace step per URL; a page still
    loading at the deadline is recorded as timed out and left to finish in the background."""

    def read(url: str) -> tuple[Any, TraceStep]:
        page, trace = call(
            step, "read_page", {"url": url}, lambda: tools.read_page(url, max_chars=max_chars)
        )
        if page is not None:
            trace.count = len(page.markdown)
            trace.note = "count = characters"
        return page, trace

    futures = {url: page_pool.submit(read, url) for url in dict.fromkeys(urls)}
    wait(futures.values(), timeout=config.READ_TIMEOUT_S)
    pages: dict[str, str] = {}
    trace: list[TraceStep] = []
    for url, future in futures.items():
        if not future.done():
            future.cancel()  # Not started yet: never runs. Running: its result is ignored.
            trace.append(
                TraceStep(
                    step=step,
                    source="read_page",
                    args={"url": url},
                    error=f"Timeout: not read within {config.READ_TIMEOUT_S:g} s",
                    duration_ms=round(config.READ_TIMEOUT_S * 1000),
                )
            )
            continue
        page, read_trace = future.result()
        trace.append(read_trace)
        if page is not None:
            pages[url] = page.markdown
    return pages, trace


_APOS = "(?:'|’|�)?"
_HEADING = r"(?:^[#*>\-\s]*|(?<=\s)(?:#{1,6}\s*|\*\*\s*))"
"""A heading's start: a line's start, or a markdown marker inside a line (some pages come
through with their headings run into the text: "... hear from you! ## Minimum Requirements")."""
_MUST = re.compile(
    _HEADING + r"(?:(?:minimum|basic|core|required|key)\s+)?(?:requirements|qualifications|"
    rf"what you{_APOS}ll need|what you need|what you should have|what we require|must haves?|"
    rf"skills you{_APOS}ll need|your expertise|your experience)\b",
    re.IGNORECASE | re.MULTILINE,
)
"""A heading that starts a posting's hard requirements ("What you should have", "Minimum
requirements", "Skills you'll need to bring", ...): wordings seen on Greenhouse, Lever, Ashby
and company pages."""
_SOFT = re.compile(
    _HEADING + rf"(?:what you bring|what we{_APOS}re looking for|what we value|who you are|"
    rf"about you|you have|we{_APOS}d love to hear from you|you(?: might| will|{_APOS}ll) thrive|"
    r"the ideal candidate|ideal candidates?)\b",
    re.IGNORECASE | re.MULTILINE,
)
"""A softer heading, used only when there is no hard one: postings such as Stripe's open with
"Who you are" prose and list the real minimums under a later heading."""


def posting_excerpt(text: str, limit: int) -> str:
    """At most `limit` characters of a posting, starting at its requirements section when it
    has a recognizable one (that is where experience and must-haves are listed). The card
    already carries the title and company, so the posting's opening pitch is left out."""
    match = _MUST.search(text) or _SOFT.search(text)
    if match:
        return short(text[match.start() :], limit)
    return short(text[_years_block(text) :], limit)


_YEARS_LINE = re.compile(
    r"^.*\b\d{1,2}\s*\+?\s*(?:(?:-|–|to)\s*\d{1,2}\s*\+?\s*)?(?:years?|yrs?)\b",
    re.IGNORECASE | re.MULTILINE,
)
_BULLET = re.compile(r"^\s*(?:[*\-•]|\d+[.)])\s")


def _years_block(text: str) -> int:
    """Where the list holding the posting's first "N years" line starts (0 if there is none),
    for postings whose requirements heading has a wording `_MUST` and `_SOFT` don't know."""
    match = _YEARS_LINE.search(text)
    if not match:
        return 0
    start = match.start()
    while start > 0:
        previous = text.rfind("\n", 0, start - 1) + 1
        line = text[previous : start - 1]
        if line.strip() and not _BULLET.match(line):
            return previous if len(line.strip()) < 80 else start  # Keep a short heading.
        start = previous
    return 0
