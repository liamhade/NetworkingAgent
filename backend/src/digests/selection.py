"""What goes in an email: the jobs and people of a search the user hasn't dealt with."""

from collections.abc import Iterable, Mapping
from typing import NamedTuple

from entities import keys
from schemas import EntityStatusKind, JobResult, PersonResult, SearchResults


class NewJob(NamedTuple):
    job: JobResult
    company: str


class NewPerson(NamedTuple):
    person: PersonResult
    company: str


class Selection(NamedTuple):
    jobs: list[NewJob]
    people: list[NewPerson]

    @property
    def keys(self) -> list[str]:
        return [j.job.key for j in self.jobs] + [p.person.key for p in self.people]


def select_new(
    results: SearchResults,
    sent: Iterable[str],
    statuses: Mapping[EntityStatusKind, Mapping[str, bool]],
) -> Selection:
    """Best jobs first. Skips what was emailed before and what is APPLIED / CONNECTED."""
    seen = set(sent)
    for marks in statuses.values():
        seen.update(key for key, active in marks.items() if active)
    jobs: list[NewJob] = []
    people: list[NewPerson] = []
    for company in keys.annotate(results).companies:
        for job in company.jobs:
            if job.key not in seen:
                seen.add(job.key)
                jobs.append(NewJob(job, company.name))
        for person in company.people:
            if person.key not in seen:
                seen.add(person.key)
                people.append(NewPerson(person, company.name))
    jobs.sort(key=lambda j: (j.job.rank is None, j.job.rank or 0, -(j.job.score or 0)))
    return Selection(jobs, people)
