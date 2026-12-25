"""A live run as a Markdown page to read and mark by hand. Works for any version's state."""

from typing import Any


def cell(text: Any) -> str:
    return " ".join(str(text).split()).replace("|", "/")


def link(title: str, url: str) -> str:
    return f"[{cell(title).replace('[', '(').replace(']', ')')}](<{url}>)" if url else cell(title)


def table(head: list[str], rows: list[list[Any]]) -> list[str]:
    lines = [f"| {' | '.join(head)} |", "|" + "---|" * len(head)]
    return lines + [f"| {' | '.join(cell(c) for c in row)} |" for row in rows]


def key(job: dict) -> str:
    return job.get("url") or f"{job.get('company')}/{job.get('title')}"


def results(ranked: list[dict]) -> list[str]:
    """The ranked jobs; the last column is empty, for the reader's own verdict."""
    rows = []
    for r in ranked:
        job = r["job"]
        sides = [r.get("goal_match"), r.get("background_fit")]
        rows.append(
            [r["rank"], r["score"], *("-" if s is None else s for s in sides)]
            + [link(job["title"], job.get("url", "")), job.get("company", "")]
            + [job.get("location", ""), r.get("reason", ""), ""]
        )
    head = ["#", "Score", "Goal", "Background", "Job", "Company", "Location", "Why", "Good? (y/n)"]
    return table(head, rows)


def left_out(state: dict) -> list[str]:
    """Jobs found but not returned, and the step that dropped them."""
    returned = {key(r["job"]) for r in state.get("ranked", [])}
    kept = {key(job) for job in state.get("postings", [])}
    rows = []
    for job in state.get("jobs", []):
        if key(job) not in returned:
            step = "ranking" if key(job) in kept else "filter"
            where = [job.get("company", ""), job.get("source", "")]
            rows.append([link(job["title"], job.get("url", "")), *where, step])
    return table(["Job", "Company", "Source", "Dropped by"], rows) if rows else ["None."]


def people(state: dict) -> list[str]:
    rows = [
        [link(p["name"], p["profile_url"]), p["title"], company["name"], p["connect_message"]]
        for company in (state.get("results") or {}).get("companies", [])
        for p in company["people"]
    ]
    return table(["Person", "Title", "Company", "Example message"], rows) if rows else []


def run_section(run: dict) -> list[str]:
    """One version's run of one goal."""
    state = run["state"]
    plan = state.get("plan") or {}
    lines = [f"### {run['version']}", ""]
    if run["error"]:
        lines += [f"**Stopped:** {cell(run['error'])}", ""]
    cost = "unknown" if run["cost_usd"] is None else f"${run['cost_usd']:.3f}"
    counts = [len(state.get(k, [])) for k in ("jobs", "postings", "ranked")]
    lines += [
        f"- Planned roles: {'; '.join(plan.get('role_titles', [])) or '-'}",
        f"- Goal terms: {'; '.join(plan.get('goal_terms', [])) or '-'}",
        f"- Jobs: {counts[0]} found, {counts[1]} sent to the ranker, {counts[2]} returned",
        f"- {run['seconds']:.0f} seconds, {cost} of LLM calls",
        "",
        *results(state.get("ranked", [])),
        "",
    ]
    if found := people(state):
        lines += ["People to connect with:", "", *found, ""]
    lines += ["<details><summary>Found but not returned</summary>", "", *left_out(state), ""]
    steps = [
        [t["step"], t["source"], t["count"], f"{t['duration_ms'] / 1000:.1f}s", t["args"]]
        + [t["error"] or t["note"]]
        for t in state.get("trace", [])
    ]
    head = ["Step", "Source", "Count", "Time", "Input", "Error or note"]
    lines += ["</details>", "", "<details><summary>Every step</summary>", ""]
    return [*lines, *table(head, steps), "", "</details>", ""]


def render(background: str, location: str, goals: list[tuple[str, str, list[dict]]]) -> str:
    """`goals`: (name, what they are looking for, one run per version)."""
    lines = ["# Live search", "", f"**Background:** {cell(background)}", ""]
    lines += [f"**Location:** {cell(location) or 'anywhere'}", ""]
    for name, looking_for, runs in goals:
        lines += [f"## {name}", "", f"**Looking for:** {cell(looking_for)}", ""]
        for run in runs:
            lines += run_section(run)
    return "\n".join(lines)
