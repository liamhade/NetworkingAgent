"""Short requirement labels for a job card, found in a posting's text without an LLM call.

`requirement_chips(text)` returns at most `MAX_CHIPS` labels, such as ["Bachelor's or equiv.",
"TS/SCI clearance"]. Years of experience are not among them: the card already shows
`years_required`. Only hard requirements are labeled: lines under a "Preferred" / "Bonus" /
"Nice to have" heading, or after "preferred" on a line, are skipped (`experience` decides
which lines those are), so a card never shows a degree the posting only wishes for.
"""

import re

from experience import required_lines

MAX_CHIPS = 2
"""Chips per card, so the card stays uncluttered: a degree and a clearance at most."""

_ABBREVIATION = r"(?=\s*(?:/|,|\(|or\b|in\b|degree))"
"""After "BS", "BA" or "MS": only a degree when a field or another degree follows, so "MS
Excel" and "a BA team" are not read as degrees."""
_DEGREES = [
    # Lowest level first: "Bachelor's or Master's" is labeled with the lowest one accepted.
    (
        "Bachelor's",
        rf"bachelor|\bB\.?[SA]\.?(?:c\.?)?\b{_ABBREVIATION}|undergraduate degree",
    ),
    (
        "Master's",
        rf"master(?:'|\u2019|\ufffd)?s?\s+(?:degree|in)\b|\bM\.?S\.?(?:c\.?)?\b{_ABBREVIATION}|\bMBA\b",
    ),
    ("PhD", r"\bph\.?\s?d\b|doctorate|doctoral degree"),
    ("JD", r"\bJ\.?D\.?\b|juris doctor"),
]
_DEGREE = [(label, re.compile(pattern, re.IGNORECASE)) for label, pattern in _DEGREES]
_EQUIVALENT = re.compile(
    r"\bor\s+(?:an?\s+|have\s+)?(?:equivalent|comparable)\b"
    r"|equivalent (?:practical |work |professional )?experience",
    re.IGNORECASE,
)
"""A degree the posting lets experience stand in for. "(or foreign equivalent)" is not one."""
_NOT_REQUIRED = re.compile(
    r"\b(?:not required|no degree|without a degree|inclusive|including)\b", re.IGNORECASE
)
"""Lines that name a degree without requiring it: "JD not required", "5+ years, inclusive
of an MS or PhD" (graduate school counts toward the years)."""

_CLEARANCES = [
    ("TS/SCI clearance", r"\bTS\s*/\s*SCI\b"),
    ("Top Secret clearance", r"\btop secret\b"),
    ("Secret clearance", r"\bsecret (?:security )?clearance\b"),
    ("Security clearance", r"\b(?:security|government) clearance\b|\bclearance (?:is )?required\b"),
]
_CLEARANCE = [(label, re.compile(pattern, re.IGNORECASE)) for label, pattern in _CLEARANCES]
_CLEARANCE_OPTIONAL = re.compile(
    r"\b(?:eligib|able to obtain|ability to obtain|willing(?:ness)? to obtain)\w*", re.IGNORECASE
)


def degree_chip(lines: list[str]) -> str:
    """The lowest degree the required lines ask for ("Bachelor's", "Master's or equiv.") or ""."""
    for line in lines:
        if _NOT_REQUIRED.search(line):
            continue
        for label, pattern in _DEGREE:
            if pattern.search(line):
                return f"{label} or equiv." if _EQUIVALENT.search(line) else label
    return ""


def clearance_chip(lines: list[str]) -> str:
    """The security clearance the required lines ask the candidate to hold already, or ""."""
    for line in lines:
        if "clearance" not in line.lower() and not re.search(r"TS\s*/\s*SCI", line, re.I):
            continue
        if _CLEARANCE_OPTIONAL.search(line):
            continue  # "Must be eligible to obtain a clearance": not a requirement to hold one.
        for label, pattern in _CLEARANCE:
            if pattern.search(line):
                return label
    return ""


def requirement_chips(text: str) -> list[str]:
    """At most `MAX_CHIPS` short labels of a posting's hard requirements besides years."""
    if not text:
        return []
    lines = required_lines(text)
    chips = [degree_chip(lines), clearance_chip(lines)]
    return [chip for chip in chips if chip][:MAX_CHIPS]
