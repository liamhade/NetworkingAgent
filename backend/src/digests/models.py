"""A digest: which saved search to run, when, and how its latest run went."""

import re
from datetime import date, datetime
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, field_validator, model_validator

import config

Unit = Literal["hour", "day", "week", "month"]
MAX_EVERY: dict[str, int] = {"hour": 168, "day": 365, "week": 52, "month": 12}
_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class Schedule(BaseModel):
    """ "Every `every` `unit`s at `time`", in the user's time zone."""

    every: int = Field(default=1, ge=1)
    unit: Unit
    weekdays: list[int] = Field(default_factory=list, description="0 = Monday; for weeks.")
    day_of_month: int = Field(default=1, ge=1, le=31, description="For months.")
    time: str = Field(description="HH:MM, 24-hour. For hours: the time the count starts from.")
    timezone: str = Field(max_length=64, description='IANA name, e.g. "America/New_York".')

    @field_validator("weekdays")
    @classmethod
    def _weekdays(cls, value: list[int]) -> list[int]:
        if any(day not in range(7) for day in value):
            raise ValueError("Weekdays go from 0 (Monday) to 6 (Sunday).")
        return sorted(set(value))

    @field_validator("time")
    @classmethod
    def _time(cls, value: str) -> str:
        if not _TIME.match(value):
            raise ValueError("Time must be HH:MM.")
        return value

    @field_validator("timezone")
    @classmethod
    def _timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (KeyError, ValueError, OSError) as exc:
            raise ValueError("Unknown time zone.") from exc
        return value

    @model_validator(mode="after")
    def _interval(self) -> "Schedule":
        if self.every > MAX_EVERY[self.unit]:
            raise ValueError(f"At most every {MAX_EVERY[self.unit]} {self.unit}s.")
        if self.unit == "week" and not self.weekdays:
            raise ValueError("Pick at least one day of the week.")
        return self


def check_minimum(schedule: Schedule) -> None:
    """Refuse too-frequent new schedules. Not in the model, so raising the limit later doesn't
    make saved digests unreadable."""
    if schedule.unit == "hour" and schedule.every < config.DIGEST_MIN_HOURS:
        raise ValueError(f"The shortest interval is every {config.DIGEST_MIN_HOURS} hours.")


class Run(BaseModel):
    """A run in progress."""

    started_at: datetime
    search_id: str | None = None
    """The search it is waiting for; None until one could be started."""
    search_attempts: int = 0
    email_attempts: int = 0
    retry_at: datetime | None = None


class LastRun(BaseModel):
    at: datetime
    status: Literal["sent", "nothing_new", "failed", "cancelled"]
    detail: str = ""
    jobs: int = 0
    people: int = 0


class Digest(BaseModel):
    id: str
    config_id: str
    """The saved search it runs (`userdata.search_configs`)."""
    schedule: Schedule
    anchor: date
    """Local date of the first run; "every 2 weeks" counts from it."""
    next_run_at: datetime
    enabled: bool = True
    created_at: datetime
    token: str
    """Secret in the email's pause link."""
    run: Run | None = None
    last_run: LastRun | None = None
    sent: list[str] = Field(default_factory=list)
    """Entity keys of jobs and people already emailed, oldest first."""
