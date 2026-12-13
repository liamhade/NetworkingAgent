"""Gathering jobs within each board's limit: shared by the plan's searches (`find_jobs`) and
the searches by company name (`company_jobs`)."""

from collections.abc import Callable
from typing import Any

from boards import BoardsConfig, effective_limit
from experience import years_required
from pipeline.state import Job
from pipeline.steps.common import call, plural, short, status, url_key
from schemas import TraceStep

GOOGLE_PER_QUERY = 10
"""Results asked of one Google job search (the tool's default)."""

JobSearch = tuple[str, int, str, str, dict, Callable[[int], list]]
"""(board id, most jobs per query, source, label, args, run(n)) of one planned job search."""


def _job_from(source: str, raw: dict[str, Any]) -> Job:
    if source == "google_search":
        return Job(
            id="",
            source=source,
            title=raw.get("title") or "",
            url=raw.get("url") or "",
            summary=f"{raw.get('site') or ''}: {raw.get('snippet') or ''}".strip(": "),
            years_required=years_required(raw.get("title"), raw.get("snippet")),
        )
    details = [raw.get(k) for k in ("job_type", "experience", "deadline", "summary")]
    return Job(
        id="",
        source=source,
        title=raw.get("title") or "",
        url=raw.get("url") or "",
        company=raw.get("company") or "",
        company_url=raw.get("company_url") or "",
        location=raw.get("location") or raw.get("work_arrangement") or "",
        salary=raw.get("salary") or "",
        summary=" · ".join(str(d) for d in details if d),
        level=raw.get("experience_level") or "",
        years_required=raw.get("years_required") or "",
        description=raw.get("description") or "",
        posted_at=raw.get("posted_at") or "",
    )


class JobCollector:
    """The jobs found so far, what each board may still add, and the trace of how."""

    def __init__(self, boards: BoardsConfig) -> None:
        self.boards = boards
        self.jobs: list[Job] = []
        self.trace: list[TraceStep] = []
        self.budget = {board_id: effective_limit(boards, board_id) for board_id in boards}
        """Jobs each board may still add; a board that is off (or unavailable) has 0."""
        self._seen: set[str] = set()

    def run(self, search: JobSearch) -> int:
        """Run one job search within its board's budget; returns the jobs it added."""
        board_id, per_query, source, label, args, fn = search
        remaining = self.budget[board_id]
        if remaining <= 0:
            self.trace.append(self.limit_reached(board_id, source, args))
            return 0
        status(f"Searching {label}")
        n = min(per_query, remaining)
        found, step = call("find_jobs", source, args, lambda: fn(n))
        self.trace.append(step)
        if found is None:
            status(f"{label} failed: {short(step.error, 120)}")
            return 0
        added = self.add(board_id, [_job_from(source, raw) for raw in found], remaining)
        step.note = f"{added} new"
        status(f"{label}: {plural(len(found), 'job')}")
        return added

    def limit_reached(self, board_id: str, source: str, args: dict[str, Any]) -> TraceStep:
        limit = self.boards[board_id].max_jobs
        return TraceStep(
            step="find_jobs",
            source=source,
            args=args,
            note=f"skipped: {board_id} reached its limit of {limit}",
        )

    def add(self, board_id: str, found: list[Job], limit: int) -> int:
        """Keep the first `limit` new jobs and charge them to the board's budget."""
        added = 0
        for job in found:
            if added >= limit:
                break
            key = url_key(job.url)
            if not job.url or not job.title or key in self._seen:
                continue
            self._seen.add(key)
            self.jobs.append(job.model_copy(update={"id": f"j{len(self.jobs) + 1}"}))
            added += 1
        self.budget[board_id] -= added
        return added
