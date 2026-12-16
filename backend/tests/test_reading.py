"""Page-reading helpers shared by the posting steps."""

import pytest

import config
from pipeline import steps


def test_posting_excerpt_jumps_to_requirements() -> None:
    text = "About us. " * 200 + "\n## Requirements\n- 4+ years of Go\n"
    excerpt = steps.posting_excerpt(text, 600)
    assert len(excerpt) <= 600
    assert "4+ years of Go" in excerpt
    assert excerpt.startswith("## Requirements")


@pytest.mark.parametrize(
    "heading",
    [
        "**What You Should Have**",
        "## What we require",
        "Minimum Requirements:",
        "Skills you’ll need to bring:",
        "### Your expertise",
        "What We Value",
        "- Basic Qualifications",
        "#### We'd love to hear from you if you have:",
        "# You Might Thrive in This Role If You",
    ],
)
def test_posting_excerpt_finds_real_headings(heading: str) -> None:
    text = "Our company pitch. " * 100 + f"\n{heading}\n- 6+ years of sales\n"
    excerpt = steps.posting_excerpt(text, 300)
    assert "6+ years of sales" in excerpt
    assert "company pitch" not in excerpt


def test_posting_excerpt_prefers_hard_requirements() -> None:
    text = "Pitch. " * 50 + "\n## Who you are\n" + "You love customers. " * 60
    text += "\n**Minimum requirements**\n- 7+ years in solutions engineering\n"
    assert "7+ years" in steps.posting_excerpt(text, 300)


def test_posting_excerpt_finds_headings_inside_a_line() -> None:
    text = "Pitch. " * 100 + "We want you! ## Minimum Requirements * 3-6 years of sales"
    assert "3-6 years of sales" in steps.posting_excerpt(text, 200)
    prose = "Pitch. " * 100 + "Here you have time to learn. 4+ years of Go."
    assert not steps.posting_excerpt(prose, 100).startswith("you have")


def test_posting_excerpt_falls_back_to_the_years_list() -> None:
    text = "Pitch. " * 100 + "\n#### Unusual heading\n- Ship things\n- 8+ years of sales\n"
    excerpt = steps.posting_excerpt(text, 200)
    assert excerpt.startswith("#### Unusual heading")
    assert "8+ years of sales" in excerpt


def test_posting_excerpt_keeps_the_start_without_a_heading() -> None:
    text = "We need 3+ years of Go. " + "More. " * 300
    assert steps.posting_excerpt(text, 100).startswith("We need 3+ years")


def test_read_pages_skips_pages_slower_than_the_timeout(monkeypatch) -> None:
    import threading

    from read_page import PageResult

    release = threading.Event()

    def fake_read(url: str, max_chars: int = 0) -> PageResult:
        if "slow" in url:
            release.wait(5)
        return PageResult(url=url, final_url=url, method="static", markdown=f"Text {url}")

    monkeypatch.setattr(config, "READ_TIMEOUT_S", 0.3)
    monkeypatch.setattr(steps.tools, "read_page", fake_read)
    try:
        pages, trace = steps.read_pages("read_postings", ["https://a/fast", "https://a/slow"], 100)
    finally:
        release.set()
    assert pages == {"https://a/fast": "Text https://a/fast"}
    slow = next(t for t in trace if t.args["url"] == "https://a/slow")
    assert slow.error.startswith("Timeout")
