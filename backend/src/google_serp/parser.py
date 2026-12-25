"""Parse Google results-page HTML (pure functions: HTML in, objects out, no browser)."""

import html as html_lib
import re
from typing import cast
from urllib.parse import parse_qs, urljoin, urlparse

from bs4 import BeautifulSoup, Tag

from .models import SearchResult

GOOGLE_ORIGIN = "https://www.google.com/"


def is_google_redirect(url: str) -> bool:
    """True for Google's result redirect links (/goto and /url)."""
    parsed = urlparse(url)
    return parsed.netloc == "www.google.com" and parsed.path in ("/goto", "/url")


def parse_meta_refresh(html: str) -> tuple[int, str] | None:
    """Return (delay_seconds, url) from a ``<meta http-equiv="refresh">`` page."""
    match = re.search(r'content="(\d+);\s*url=([^"]+)"', html)
    if not match:
        return None
    return int(match.group(1)), html_lib.unescape(match.group(2))


def _clean_url(href: str) -> str:
    """Unwrap old-style /url?q=... links; make relative links absolute."""
    if href.startswith("/url?"):
        target = parse_qs(urlparse(href).query).get("q", [""])[0]
        if target:
            return target
    return urljoin(GOOGLE_ORIGIN, href)


def _result_container(h3: Tag, link: Tag) -> Tag:
    """The block holding one result's snippet, breadcrumb and site name."""
    return (
        h3.find_parent("div", class_="MjjYud")
        or h3.find_parent("div", class_="tF2Cxc")
        or h3.find_parent("div", class_="g")
        or h3.find_parent("div", attrs={"data-hveid": True})
        or cast(Tag, link.parent)  # a found <a> always has a parent
    )


def _display_url(container: Tag) -> str:
    """The breadcrumb. <cite> holds it for most sites, but metadata such as
    "8 comments · 3 years ago" for forums and videos."""
    for cite in container.find_all("cite"):
        text = cite.get_text(" ", strip=True)
        if text.startswith("http"):
            return text
    return ""


def _first_text(container: Tag, selector: str) -> str:
    """The text of the first match of `selector`, or ""."""
    tag = container.select_one(selector)
    return tag.get_text(" ", strip=True) if tag else ""


def parse_results(html: str) -> list[SearchResult]:
    """The organic results on a results page, in page order."""
    soup = BeautifulSoup(html, "html.parser")
    # Anchor on <a href><h3>title</h3></a>. It has stayed stable across Google
    # layout changes, while the class names around it are obfuscated and change.
    root = soup.select_one("#rso") or soup.select_one("#search") or soup
    results: list[SearchResult] = []
    seen: set[str] = set()

    for h3 in root.find_all("h3"):
        link = h3.find_parent("a", href=True)
        if link is None:  # e.g. the "AI Mode" heading
            continue
        url = _clean_url(str(link["href"]))
        if url in seen:
            continue
        host = urlparse(url).netloc
        # Skip Google's own links (maps, "more results", ...), keep redirects.
        if not is_google_redirect(url) and (
            not url.startswith("http") or host.endswith("google.com")
        ):
            continue

        container = _result_container(h3, link)

        seen.add(url)
        results.append(
            SearchResult(
                title=h3.get_text(" ", strip=True),
                url=url,
                display_url=_display_url(container),
                snippet=_first_text(
                    container, 'div.VwiC3b, div[data-sncf], div[style*="-webkit-line-clamp"]'
                ),
                site_name=_first_text(container, "span.VuuXrf").replace("\xa0", " "),
                google_url=url if is_google_redirect(url) else "",
            )
        )

    return results
