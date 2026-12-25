"""When digests run: intervals, time zones, daylight saving, short months."""

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from digests.models import Schedule
from digests.schedule import first_run, next_run

NY = "America/New_York"


def make(unit: str, **fields) -> Schedule:
    return Schedule.model_validate({"unit": unit, "time": "08:00", "timezone": NY, **fields})


def runs(schedule: Schedule, now: datetime, count: int) -> list[str]:
    """The first `count` runs, as local "Mon 2026-12-21 08:00" strings."""
    anchor, run = first_run(schedule, now)
    found = []
    for _ in range(count):
        found.append(run.astimezone(ZoneInfo(schedule.timezone)).strftime("%a %Y-%m-%d %H:%M"))
        run = next_run(schedule, anchor, run)
    return found


TUESDAY_3PM = datetime(2026, 12, 22, 20, 0, tzinfo=UTC)  # 15:00 in New York


def test_daily_starts_tomorrow_once_todays_time_passed() -> None:
    assert runs(make("day"), TUESDAY_3PM, 2) == ["Wed 2026-12-23 08:00", "Thu 2026-12-24 08:00"]
    assert runs(make("day", time="17:30"), TUESDAY_3PM, 1) == ["Tue 2026-12-22 17:30"]


def test_a_run_at_exactly_now_is_not_repeated() -> None:
    schedule = make("day", time="15:00")
    assert next_run(schedule, date(2026, 12, 1), TUESDAY_3PM) > TUESDAY_3PM


def test_weekdays() -> None:
    schedule = make("week", weekdays=[0, 1, 2, 3, 4])
    assert runs(schedule, TUESDAY_3PM, 4) == [
        "Wed 2026-12-23 08:00",
        "Thu 2026-12-24 08:00",
        "Fri 2026-12-25 08:00",
        "Mon 2026-12-28 08:00",
    ]


def test_every_two_weeks_counts_from_the_first_run() -> None:
    schedule = make("week", every=2, weekdays=[0])
    assert runs(schedule, TUESDAY_3PM, 3) == [
        "Mon 2026-12-28 08:00",
        "Mon 2027-01-11 08:00",
        "Mon 2027-01-25 08:00",
    ]


def test_every_three_days_keeps_its_rhythm_after_downtime() -> None:
    schedule = make("day", every=3)
    anchor, _ = first_run(schedule, TUESDAY_3PM)
    later = next_run(schedule, anchor, datetime(2027, 2, 1, tzinfo=UTC))
    assert (later.date() - anchor).days % 3 == 0


def test_month_end_is_clamped() -> None:
    schedule = make("month", day_of_month=31)
    assert runs(schedule, TUESDAY_3PM, 4) == [
        "Thu 2026-12-31 08:00",
        "Sun 2027-01-31 08:00",
        "Sun 2027-02-28 08:00",
        "Wed 2027-03-31 08:00",
    ]


def test_every_three_months() -> None:
    schedule = make("month", every=3, day_of_month=1)
    assert runs(schedule, TUESDAY_3PM, 3) == [
        "Fri 2027-01-01 08:00",
        "Thu 2027-04-01 08:00",
        "Thu 2027-07-01 08:00",
    ]


def test_hours_count_from_the_start_time() -> None:
    assert runs(make("hour", every=6), TUESDAY_3PM, 3) == [
        "Tue 2026-12-22 20:00",
        "Wed 2026-12-23 02:00",
        "Wed 2026-12-23 08:00",
    ]


def test_local_time_survives_daylight_saving() -> None:
    before = datetime(2027, 3, 13, 14, 0, tzinfo=UTC)  # Clocks change on 2027-03-14.
    anchor, first = first_run(make("day"), before)
    assert first == datetime(2027, 3, 14, 12, 0, tzinfo=UTC)  # 08:00 EDT, not EST
    schedule = make("day", time="02:30")  # Doesn't exist that day: runs once, soon after.
    times = runs(schedule, datetime(2027, 3, 14, 5, 0, tzinfo=UTC), 2)
    assert times == ["Sun 2027-03-14 03:30", "Mon 2027-03-15 02:30"]


@pytest.mark.parametrize(
    "fields",
    [
        {"unit": "week"},
        {"unit": "week", "weekdays": [7]},
        {"unit": "day", "every": 0},
        {"unit": "month", "every": 13},
        {"unit": "month", "day_of_month": 32},
        {"unit": "day", "time": "24:00"},
        {"unit": "day", "timezone": "Mars/Base"},
        {"unit": "day", "timezone": "../../etc/passwd"},
        {"unit": "year"},
    ],
)
def test_bad_schedules_are_refused(fields: dict) -> None:
    with pytest.raises(ValidationError):
        make(**fields)
