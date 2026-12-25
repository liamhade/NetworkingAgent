"""When a digest runs. Everything is worked out in the user's time zone, returned in UTC."""

import calendar
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from digests.models import Schedule


def _at(schedule: Schedule, day: date) -> datetime:
    local = datetime.combine(day, time.fromisoformat(schedule.time), ZoneInfo(schedule.timezone))
    return local.astimezone(UTC)


def _today(schedule: Schedule, now: datetime) -> date:
    return now.astimezone(ZoneInfo(schedule.timezone)).date()


def first_run(schedule: Schedule, now: datetime) -> tuple[date, datetime]:
    """(anchor, first run) for a new schedule: the soonest matching time, whatever `every` is."""
    today = _today(schedule, now)
    if schedule.unit == "hour":
        return today, next_run(schedule, today, now)
    first = next_run(schedule.model_copy(update={"every": 1}), today, now)
    return _today(schedule, first), first


def _next_monthly(schedule: Schedule, anchor: date, start: date, after: datetime) -> datetime:
    """`next_run` for a monthly schedule, looking from `start` on. A day the month doesn't
    have (the 31st) means its last day."""
    every = schedule.every
    months = (start.year - anchor.year) * 12 + start.month - anchor.month
    count = months // every
    while True:
        index = anchor.month - 1 + count * every
        year, month = anchor.year + index // 12, index % 12 + 1
        last = calendar.monthrange(year, month)[1]
        run = _at(schedule, date(year, month, min(schedule.day_of_month, last)))
        if run > after:
            return run
        count += 1


def next_run(schedule: Schedule, anchor: date, after: datetime) -> datetime:
    """The first run strictly later than `after`."""
    every = schedule.every
    if schedule.unit == "hour":
        base, step = _at(schedule, anchor), timedelta(hours=every)
        return base + step * ((after - base) // step + 1)

    start = max(anchor, _today(schedule, after))
    if schedule.unit == "month":
        return _next_monthly(schedule, anchor, start, after)

    monday = anchor - timedelta(days=anchor.weekday())
    day = start
    while True:
        elapsed = (day - (monday if schedule.unit == "week" else anchor)).days
        if schedule.unit == "week":
            matches = day.weekday() in schedule.weekdays and elapsed // 7 % every == 0
        else:
            matches = elapsed % every == 0
        if matches and (run := _at(schedule, day)) > after:
            return run
        day += timedelta(days=1)
