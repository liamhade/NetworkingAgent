"""Find a job posting's required years of experience in its text, without an LLM call.

`years_required(*texts)` returns a short label such as "3+ years" or "2-4 years" (or "" when
the text says nothing about it), which the ranking step reads next to each job so it can
score jobs that need far more experience than the user has as weak fits.

When a posting names several numbers ("5+ years overall, 2+ years of Python"; "8+ years,
including 4+ years managing teams") the largest required minimum is kept: the smaller ones
are parts of it, and keeping them made senior jobs look junior. Numbers the posting only
prefers (under a "Preferred" / "Bonus" / "Nice to have" heading, or after "preferred" on the
same line) are left out.
"""

import re

_NUM = r"(\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|twelve|fifteen)"
_WORDS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "twelve": 12,
    "fifteen": 15,
}
_YEARS = r"\s*(?:\(\d{1,2}\)\s*)?(?:years?|yrs?)\b"
# Experience must follow within a few words ("5 years of hands-on product experience").
_OF_EXPERIENCE = r"(?=[^.;\n]{0,60}?\b(?:experience|exp\b|background|track record|working))"

_RANGE = re.compile(rf"\b{_NUM}\s*\+?\s*(?:-|–|—|to)\s*{_NUM}\s*\+?{_YEARS}", re.IGNORECASE)
_PLUS = re.compile(rf"\b{_NUM}\s*\+{_YEARS}", re.IGNORECASE)
_MINIMUM = re.compile(
    rf"\b(?:at\s+least|minimum(?:\s+of)?|min\.?|no\s+less\s+than|more\s+than|over)\s+{_NUM}"
    rf"\s*\+?{_YEARS}",
    re.IGNORECASE,
)
_PLAIN = re.compile(rf"\b{_NUM}{_YEARS}\s*(?:of\s+)?{_OF_EXPERIENCE}", re.IGNORECASE)
_MAX_YEARS = 25  # Larger numbers are company ages ("for 40 years"), not requirements.


def _number(text: str) -> int:
    return int(text) if text.isdigit() else _WORDS[text.lower()]


_PREFERRED = re.compile(
    r"\b(?:preferred|bonus|nice[- ]to[- ]haves?|pluses|ideally|desired)\b", re.IGNORECASE
)
_HEADING_LINE = re.compile(r"^(?!.*\d)\s*(?:#+\s*\S.*|\*\*[^*]+\*\*:?|[^\s*\-•][^.!?]{0,70}:)\s*$")
"""A short line that heads a section: "## Nice to have", "**Bonus points**", "Preferred:"."""


def _required_lines(text: str) -> list[str]:
    """The lines of `text` that state requirements, each with any preferred-only part cut off."""
    lines: list[str] = []
    preferred = False
    for line in text.splitlines():
        if _HEADING_LINE.match(line):
            preferred = bool(_PREFERRED.search(line))
            continue
        if preferred:
            continue
        inline = _PREFERRED.search(line)
        lines.append(line[: inline.start()] if inline else line)
    return lines


def years_required(*texts: str | None) -> str:
    """The experience the texts require, as "N+ years" / "N-M years", or "": the largest
    required minimum (see the module docstring)."""
    found: list[tuple[int, int | None]] = []
    for line in _required_lines("\n".join(t for t in texts if t)):
        found.extend(_years_in(line))
    if not found:
        return ""
    low, high = max(found, key=lambda item: (item[0], item[1] is None))
    if high is not None:
        return f"{low}-{high} years"
    return f"{low}+ year" if low == 1 else f"{low}+ years"


def _years_in(text: str) -> list[tuple[int, int | None]]:
    """Every (minimum, maximum or None) of experience stated in `text`."""
    found: list[tuple[int, int | None]] = []
    for match in _RANGE.finditer(text):
        low, high = _number(match.group(1)), _number(match.group(2))
        if low < high <= _MAX_YEARS:
            found.append((low, high))
    spans = [m.span() for m in _RANGE.finditer(text)]
    for pattern in (_PLUS, _MINIMUM, _PLAIN):
        for match in pattern.finditer(text):
            if any(start <= match.start() < end for start, end in spans):
                continue  # Already counted as part of a range.
            years = _number(match.group(1))
            if years <= _MAX_YEARS:
                found.append((years, None))
    return found
