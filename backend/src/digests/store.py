"""Digests per user: `<DATABASE_DIR>/users/<user_id>/digests.json`, `{"digests": [Digest]}`.

Keep all access to this storage in this module (Supabase later).
"""

import hmac
import json
import logging
import secrets
import threading
import uuid
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import config
from digests.models import Digest, Schedule
from digests.schedule import first_run
from userdata import accounts, storage

log = logging.getLogger(__name__)
_lock = threading.Lock()  # The API and the scheduler thread both write.


class TooManyDigests(ValueError):
    pass


def _path(user_id: str) -> Path:
    return accounts.user_dir(user_id) / "digests.json"


def _read(user_id: str) -> list[Digest]:
    path = _path(user_id)
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return [Digest.model_validate(item) for item in data["digests"]]
    except (OSError, ValueError, KeyError, TypeError):
        log.exception("Could not read a digests file")
        return []  # A corrupt file must not take the page down.


def _write(user_id: str, digests: list[Digest]) -> None:
    storage.write_atomic(_path(user_id), {"digests": [d.model_dump(mode="json") for d in digests]})


def list_digests(user_id: str) -> list[Digest]:
    with _lock:
        return _read(user_id)


def create(user_id: str, config_id: str, schedule: Schedule, now: datetime) -> Digest:
    anchor, first = first_run(schedule, now)
    digest = Digest(
        id=uuid.uuid4().hex,
        config_id=config_id,
        schedule=schedule,
        anchor=anchor,
        next_run_at=first,
        created_at=now,
        token=secrets.token_urlsafe(32),
    )
    with _lock:
        digests = _read(user_id)
        if len(digests) >= config.MAX_DIGESTS_PER_USER:
            raise TooManyDigests(f"You can have up to {config.MAX_DIGESTS_PER_USER} email digests.")
        _write(user_id, [*digests, digest])
    return digest


def update(user_id: str, digest_id: str, change: Callable[[Digest], Digest]) -> Digest | None:
    """Apply `change` to the stored digest; None if it is gone. `change` runs under the lock."""
    with _lock:
        digests = _read(user_id)
        for index, digest in enumerate(digests):
            if digest.id == digest_id:
                digests[index] = change(digest)
                _write(user_id, digests)
                return digests[index]
    return None


def delete(user_id: str, digest_id: str) -> bool:
    with _lock:
        digests = _read(user_id)
        kept = [d for d in digests if d.id != digest_id]
        if len(kept) == len(digests):
            return False
        _write(user_id, kept)
    return True


def find_by_token(token: str) -> tuple[str, Digest] | None:
    """(user id, digest) for a pause link."""
    for user in accounts.list_users():
        for digest in list_digests(user.id):
            if hmac.compare_digest(digest.token.encode(), token.encode()):
                return user.id, digest
    return None


def pause(digest: Digest) -> Digest:
    """Switched off, dropping a run in progress so its email isn't sent."""
    return digest.model_copy(update={"enabled": False, "run": None})
