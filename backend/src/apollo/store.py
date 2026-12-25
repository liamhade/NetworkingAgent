"""Looked-up emails and the daily lookup count, per user.

Layout: `<DATABASE_DIR>/users/<user_id>/emails.json`:

    {"results": {"<person key>": {"status": "found", "email": "...", "email_status": "...",
                                  "looked_up_at": "..."}},
     "usage": {"<YYYY-MM-DD>": {"lookups": 3}}}

Keep all email storage access in this module (Supabase later).
"""

import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ValidationError

from userdata import accounts, storage

NOT_FOUND_DAYS = 30
"""How long "no email found" is remembered before another lookup is allowed."""

_lock = threading.Lock()  # Endpoints run in a thread pool; serialize read-modify-write.


class EmailResult(BaseModel):
    status: Literal["found", "not_found"]
    email: str = ""
    email_status: str = ""
    looked_up_at: datetime


def _path(user_id: str) -> Path:
    return accounts.user_dir(user_id) / "emails.json"


def _read(user_id: str) -> dict:
    return storage.read_keyed(_path(user_id), ("results", "usage"))


def _current(entry: dict) -> EmailResult | None:
    """The entry, unless it is damaged or an expired "not found"."""
    try:
        result = EmailResult.model_validate(entry)
    except ValidationError:
        return None
    age = datetime.now(UTC) - result.looked_up_at
    if result.status == "not_found" and age > timedelta(days=NOT_FOUND_DAYS):
        return None
    return result


def get_results(user_id: str) -> dict[str, EmailResult]:
    with _lock:
        entries = _read(user_id)["results"]
    current = {key: _current(entry) for key, entry in entries.items()}
    return {key: result for key, result in current.items() if result}


def save_result(user_id: str, key: str, result: EmailResult) -> None:
    with _lock:
        data = _read(user_id)
        data["results"][key] = result.model_dump(mode="json")
        storage.write_atomic(_path(user_id), data)


def _count(user_id: str, change: int, limit: int | None = None) -> bool:
    day = datetime.now(UTC).date().isoformat()
    with _lock:
        data = _read(user_id)
        used = int(data["usage"].get(day, {}).get("lookups", 0))
        if limit is not None and used >= limit:
            return False
        data["usage"] = {day: {"lookups": max(0, used + change)}}  # Only today matters.
        storage.write_atomic(_path(user_id), data)
    return True


def reserve_lookup(user_id: str, limit: int) -> bool:
    """Count one lookup for today; False if the user already made `limit`."""
    return _count(user_id, 1, limit)


def refund_lookup(user_id: str) -> None:
    _count(user_id, -1)
