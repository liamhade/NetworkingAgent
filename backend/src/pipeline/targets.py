"""The companies and roles a user limits a search to: name and title matching, board slugs and
the "nothing found" message. Pure functions, no I/O.

The LLM judges how similar a job is to the target roles; the code here decides whether a job is
at a target company. Company names match only when equal after normalising ("Meta" = "Meta
Platforms, Inc.", but not "Metabase"). See `docs/company-role-search-filter/plan.md`.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlsplit

import ats
from entities.keys import normalize_company_name, normalize_text
from pipeline.state import Job, SearchPlan
from schemas import SearchRequest

MAX_ALIASES = 2
"""Other names per company the plan step may add."""
MAX_SLUGS = 4
"""Board slugs tried per company and ATS provider."""

_GENERIC_ENDINGS = {
    "technologies", "technology", "group", "holdings", "platforms", "company", "hq", "usa", "us",
}  # fmt: skip

# --------------------------------------------------------------------------- companies


def _core_words(name: str) -> list[str]:
    """The words that identify a company: no leading "the", legal suffix or generic last word,
    but always at least one word (none only for a name without letters or digits)."""
    words = normalize_company_name(name).split()
    if len(words) > 1 and words[0] == "the":
        words = words[1:]
    if len(words) > 1 and words[-1] in _GENERIC_ENDINGS:
        words = normalize_company_name(" ".join(words[:-1])).split()
    return words


def company_id(name: str) -> str:
    """What two names of the same company have in common: "Door Dash, Inc." -> "doordash"."""
    return "".join(_core_words(name))


_JOB_SITES = {
    "adzuna", "breezy", "builtin", "builtinnyc", "careerbuilder", "dice", "facebook", "glassdoor",
    "google", "greenhouse", "icims", "indeed", "instagram", "jobvite", "joinhandshake",
    "lensa", "lever", "levels", "linkedin", "monster", "myworkdaysite", "reddit", "simplyhired",
    "smartrecruiters", "talent", "theladders", "themuse", "twitter", "usajobs", "wellfound",
    "workable", "workday", "x", "youtube", "ziprecruiter", "ashbyhq", "bamboohr", "rippling",
    "conservationjobboard",
}  # fmt: skip
"""Sites that carry other employers' postings: their host never says who is hiring."""
_TENANT_SITE = "myworkdayjobs"
"""Workday's careers sites are `<company>.wd5.myworkdayjobs.com`."""
_SITE_ENDINGS = ("hq", "careers", "jobs", "inc")
"""What companies append to their name in a domain or board slug ("datadoghq.com")."""
_COUNTRY_SECOND_LEVEL = {"co", "com", "org", "net", "ac", "gov"}


def _site_name(host: str) -> str:
    """The registrable name of a host: "careers.stripe.com" -> "stripe", "www.bbc.co.uk" ->
    "bbc". "" for job sites and for anything that isn't a domain."""
    labels = [label for label in host.lower().split(".") if label]
    if len(labels) < 2:
        return ""
    if len(labels) > 2 and len(labels[-1]) == 2 and labels[-2] in _COUNTRY_SECOND_LEVEL:
        labels = labels[:-1]
    name = labels[-2]
    if name == _TENANT_SITE:
        return labels[0] if len(labels) > 2 else ""
    return "" if name in _JOB_SITES else name


class CompanyMatcher:
    """Says which target company, if any, a name, URL or title belongs to.

    `names` maps each company as the user typed it to its aliases. Repeats of one company
    ("Stripe", "Stripe, Inc.") count once, and a name the user typed beats an alias."""

    def __init__(self, names: Mapping[str, Sequence[str]]) -> None:
        self._by_id: dict[str, str] = {}
        self._names: dict[str, list[str]] = {}
        for company in names:
            key = company_id(company)
            if key and key not in self._by_id:
                self._by_id[key] = company
                self._names[company] = [company]
        for company in self._names:
            for alias in names[company][:MAX_ALIASES]:
                key = company_id(alias)
                if key and key not in self._by_id:
                    self._by_id[key] = company
                    self._names[company].append(alias)

    @property
    def companies(self) -> list[str]:
        """The target companies, in the user's spelling and order."""
        return list(self._names)

    def names(self, company: str) -> list[str]:
        """`company` and its aliases."""
        return self._names[company]

    def match(self, name: str) -> str | None:
        """The target company `name` is (in the user's spelling), or None."""
        return self._by_id.get(company_id(name))

    def match_url(self, url: str) -> str | None:
        """The target company a posting's URL belongs to: by its ATS board slug, or by the
        site's own name. Never by a job site's host."""
        try:
            ref = ats.parse_url(url)
            label = ref.slug if ref else _site_name(urlsplit(url.strip()).hostname or "")
        except ValueError:
            return None
        key = company_id(label)
        for ending in ("", *_SITE_ENDINGS):
            if key.endswith(ending) and (found := self._by_id.get(key.removesuffix(ending))):
                return found
        return None

    def mentioned(self, text: str) -> str | None:
        """The target company whose name appears in `text` as whole words, or None."""
        padded = f" {normalize_text(text)} "
        for company, names in self._names.items():
            for name in names:
                words = " ".join(_core_words(name))
                if f" {words} " in padded or f" {company_id(name)} " in padded:
                    return company
        return None


def slugs(names: Iterable[str]) -> list[str]:
    """Board slugs to try for a company's `names`, likeliest first: compact and hyphenated,
    without and with the suffixes ("doordash", "door-dash", "doordashinc")."""
    words = [
        (normalize_company_name(n).split(), _core_words(n), normalize_text(n).split())
        for n in names
    ]
    tried: list[str] = []
    for form in range(3):
        for joiner in ("", "-"):
            tried += [joiner.join(variants[form]) for variants in words]
    valid = [s for s in tried if re.fullmatch(r"[a-z0-9][a-z0-9-]*", s)]
    return list(dict.fromkeys(valid))[:MAX_SLUGS]


_LANDING_PAGES = {
    "career", "careers", "job", "jobs", "openings", "open-positions", "open-roles", "positions",
    "join-us", "work-with-us", "opportunities", "search", "all-jobs", "early-careers", "students",
}  # fmt: skip


_LIST_TITLE = re.compile(
    r"^(now hiring: *)?\d[\d,+]* .*\bjobs\b|\bjobs\b.*\b(hiring (now|near)|near you|open roles)\b",
    re.IGNORECASE,
)


def is_job_list(title: str) -> bool:
    """True for the title of a job site's list: "60 Ramp Jobs Hiring Near You"."""
    return bool(_LIST_TITLE.search(title))


def is_landing_page(url: str) -> bool:
    """True for a page that lists jobs rather than being one: an ATS board, a site's home or
    its careers page. Google returns these for a company name; they are not open positions."""
    try:
        parts = urlsplit(url.strip())
        ref = ats.parse_url(url)
    except ValueError:
        return False
    if any(re.fullmatch(r"\d{4,}|[0-9a-f-]{32,}", value) for _, value in parse_qsl(parts.query)):
        return False  # A posting id in the query: "?gh_jid=123456".
    if ref is not None:
        return ref.job_id is None
    segments = [s.lower().removesuffix(".html") for s in parts.path.split("/") if s]
    return (
        not segments
        or segments[-1] in _LANDING_PAGES
        or bool(re.search(r"-jobs(-|\.|$)", segments[-1]))  # ".../ramp-jobs"
    )


# ------------------------------------------------------------------------------- roles

_WORD = re.compile(r"[\w+#]+")
_NOT_ROLE_WORDS = {
    "a", "an", "and", "at", "for", "in", "job", "jobs", "of", "on", "or", "position", "positions",
    "role", "roles", "the", "to", "with", "senior", "sr", "junior", "jr", "entry",
    "mid", "level", "remote", "hybrid", "ii", "iii", "iv",
}  # fmt: skip


def role_words(text: str) -> set[str]:
    """The words of a title or role that say what the work is (no seniority or filler)."""
    words = {w for w in _WORD.findall(text.lower()) if w not in _NOT_ROLE_WORDS}
    return {w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in words}


def title_overlap(title: str, roles: Iterable[str]) -> float:
    """How much of the closest role's words `title` has, 0 to 1. For ordering only: similar
    roles can be worded differently, so a low overlap never drops a job."""
    words = role_words(title)
    shares = [len(words & wanted) / len(wanted) for r in roles if (wanted := role_words(r))]
    return max(shares, default=0.0)


def title_matches(job: Job, roles: Iterable[str]) -> bool:
    """True when the title has every word of one of `roles`. The stand-in for the ranker's
    judgement when its call failed."""
    return title_overlap(job.title, roles) == 1


# ------------------------------------------------------------------- a search's targets


@dataclass(frozen=True)
class Targets:
    """What one search is limited to. Both empty: an ordinary search."""

    companies: CompanyMatcher
    limit_companies: bool
    """True when the user named companies. Not the same as "the matcher knows some": a name
    without letters or digits matches nothing, and must not open the search to everyone."""
    roles: list[str]
    role_titles: list[str]
    """The target roles and the plan's short titles for them, for title matching."""

    @classmethod
    def of(cls, request: SearchRequest, plan: SearchPlan) -> "Targets":
        aliases = {a.company: a.aliases for a in plan.company_aliases}
        return cls(
            companies=CompanyMatcher({c: aliases.get(c, []) for c in request.companies}),
            limit_companies=bool(request.companies),
            roles=request.roles,
            role_titles=[*request.roles, *plan.role_titles],
        )

    def __bool__(self) -> bool:
        return self.limit_companies or bool(self.roles)


def nothing_found(request: SearchRequest) -> str:
    """The message for a limited search without results; names the limits it ran with."""
    text = "No open positions"
    if request.roles:
        text += " similar to " + either([f'"{_short(r)}"' for r in request.roles])
    text += " found"
    if request.companies:
        text += f" at {either(request.companies)}"
        advice = "Turn on more search boards or check the spelling."
    else:
        advice = "Turn on more search boards, or try a broader role or location."
    return f"{text} on the boards searched. {advice}"


def _short(text: str, limit: int = 60) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def either(names: Sequence[str], word: str = "or") -> str:
    """ "Ramp, Stripe or Notion"."""
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} {word} {names[-1]}"
