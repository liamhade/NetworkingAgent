"""Move digests forward: start due searches, and email the results of finished ones.

`tick(now)` never waits for a search. Each digest's progress is stored in its `run`, so the
next tick (or the next server process) carries on from there.
"""

import logging
from collections.abc import Iterator
from datetime import datetime, timedelta

from pydantic import ValidationError

import config
import mailer
import search_runs
from auth import access
from digests import render, store
from digests.models import Digest, LastRun, Run
from digests.schedule import next_run
from digests.selection import select_new
from schemas import SavedSearch, SearchRequest
from userdata import accounts, history, search_configs, statuses

log = logging.getLogger(__name__)

MAX_SEARCH_ATTEMPTS = 3
MAX_EMAIL_ATTEMPTS = 4
RETRY_DELAY = timedelta(minutes=5)
MAX_SENT_KEYS = 5000


def recipient(user: accounts.User) -> str:
    """The account's own email. Without accounts (local development): `OWNER_EMAIL`, or ""."""
    if config.accounts_active():
        return user.display_name if "@" in user.display_name else ""
    return config.OWNER_EMAIL


def may_run(user: accounts.User) -> bool:
    """False once the owner took the user off the whitelist."""
    if not config.accounts_active():
        return True
    return access.status_of(user.id, user.display_name) == "approved"


def _advance_safely(user: accounts.User, digest: Digest, now: datetime) -> Digest | None:
    """`_advance`, with a failure recorded on the digest instead of raised."""
    try:
        return _advance(user, digest, now)
    except Exception:  # noqa: BLE001
        log.exception("Digest %s failed", digest.id)
        return _finish(user.id, digest.id, now, "failed", "Something went wrong.")


def _all_digests() -> Iterator[tuple[accounts.User, Digest]]:
    for user in accounts.list_users():
        for digest in store.list_digests(user.id):
            yield user, digest


def _advance_all(now: datetime) -> tuple[list[tuple[accounts.User, Digest, datetime]], bool]:
    """Advance every digest. Returns those waiting to search (with when their run began)
    and whether a digest search is under way."""
    waiting: list[tuple[accounts.User, Digest, datetime]] = []
    searching = False
    for user, digest in _all_digests():
        current = _advance_safely(user, digest, now)
        if current is None or current.run is None:
            continue
        if current.run.search_id is None:
            if current.run.retry_at is None or current.run.retry_at <= now:
                waiting.append((user, current, current.run.started_at))
        elif current.run.email_attempts == 0:
            searching = True
    return waiting, searching


def tick(now: datetime) -> None:
    """One pass over every user's digests. One failing digest never stops the others."""
    waiting, searching = _advance_all(now)
    # One digest search at a time, longest-waiting first, so the site stays usable.
    if searching or not waiting:
        return
    user, digest, _ = min(waiting, key=lambda item: item[2])
    try:
        _start_search(user, digest, now)
    except Exception:  # noqa: BLE001
        log.exception("Digest %s could not start its search", digest.id)
        _finish(user.id, digest.id, now, "failed", "The search could not be started.")


def _advance(user: accounts.User, digest: Digest, now: datetime) -> Digest | None:
    """Begin a due run, or follow the search (then the email) of one in progress."""
    due = digest.enabled and digest.next_run_at <= now
    if digest.run is None and not due:
        return digest
    if not may_run(user):
        store.update(user.id, digest.id, store.pause)
        return _finish(user.id, digest.id, now, "failed", "This account no longer has access.")
    if digest.run is None:
        return store.update(user.id, digest.id, lambda d: _begin(d, now))
    if digest.run.search_id is None or (digest.run.retry_at and digest.run.retry_at > now):
        return digest

    record = history.get_search(user.id, digest.run.search_id)
    if record is None:
        return _finish(user.id, digest.id, now, "failed", "Its search was deleted.")
    if record.status == "running":
        return digest
    if record.status == "cancelled":
        return _finish(user.id, digest.id, now, "cancelled", "Its search was cancelled.")
    if record.status == "error":
        if digest.run.search_attempts >= MAX_SEARCH_ATTEMPTS:
            detail = record.error or "The search failed."
            return _finish(user.id, digest.id, now, "failed", detail)
        return _change_run(user.id, digest.id, search_id=None, retry_at=now + RETRY_DELAY)
    return _deliver(user, digest, record, now)


def _begin(digest: Digest, now: datetime) -> Digest:
    """Start a run. The next one is counted from now, so missed runs are not repeated."""
    if digest.run is not None or not digest.enabled:
        return digest  # Changed by the API since it was read.
    upcoming = next_run(digest.schedule, digest.anchor, now)
    return digest.model_copy(update={"run": Run(started_at=now), "next_run_at": upcoming})


def _change_run(user_id: str, digest_id: str, **changes: object) -> Digest | None:
    """Update the run in progress; a run dropped meanwhile (paused) stays dropped."""
    return store.update(
        user_id,
        digest_id,
        lambda d: d.model_copy(update={"run": d.run.model_copy(update=changes) if d.run else None}),
    )


def _finish(
    user_id: str,
    digest_id: str,
    now: datetime,
    status: str,
    detail: str = "",
    jobs: int = 0,
    people: int = 0,
    sent: list[str] | None = None,
) -> Digest | None:
    outcome = LastRun.model_validate(
        {"at": now, "status": status, "detail": detail, "jobs": jobs, "people": people}
    )
    return store.update(
        user_id,
        digest_id,
        lambda d: d.model_copy(
            update={
                "run": None,
                "last_run": outcome,
                "sent": [*d.sent, *(sent or [])][-MAX_SENT_KEYS:],
            }
        ),
    )


def _start_search(user: accounts.User, digest: Digest, now: datetime) -> None:
    saved = search_configs.get_config(user.id, digest.config_id)
    if saved is None:
        store.update(user.id, digest.id, store.pause)
        _finish(user.id, digest.id, now, "failed", "Paused: its saved search was deleted.")
        return
    try:
        request = SearchRequest.model_validate(saved.params.model_dump())
    except ValidationError:
        detail = "The saved search needs a background and what you're looking for."
        _finish(user.id, digest.id, now, "failed", detail)
        return
    search_id = history.new_search_id()
    try:
        search_runs.start(user.id, request, search_id)
    except search_runs.TooManySearches:
        return  # Still waiting; the next tick tries again.
    attempts = digest.run.search_attempts + 1 if digest.run else 1
    _change_run(user.id, digest.id, search_id=search_id, search_attempts=attempts, retry_at=None)


def _deliver(
    user: accounts.User, digest: Digest, record: SavedSearch, now: datetime
) -> Digest | None:
    selection = select_new(record.results, digest.sent, statuses.get_statuses(user.id))
    if not selection.keys:
        return _finish(user.id, digest.id, now, "nothing_new")
    saved = search_configs.get_config(user.id, digest.config_id)
    email = render.render(selection, saved.name if saved else record.title, digest.token)
    link = render.pause_url(digest.token)
    headers = {
        "List-Unsubscribe": f"<{link}>",
        "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
    }
    try:
        to = recipient(user)
        if not to or not mailer.configured():
            raise mailer.MailError("Email is not set up on this server.", retry=False)
        mailer.send(
            to=to,
            subject=email.subject,
            html=email.html,
            text=email.text,
            key=f"digest-{record.id}",
            headers=headers if link else None,
        )
    except mailer.MailError as exc:
        attempts = digest.run.email_attempts + 1 if digest.run else 1
        if not exc.retry or attempts >= MAX_EMAIL_ATTEMPTS:
            return _finish(user.id, digest.id, now, "failed", str(exc))
        retry_at = now + RETRY_DELAY * 2 ** (attempts - 1)
        return _change_run(user.id, digest.id, email_attempts=attempts, retry_at=retry_at)
    log.info(
        "Digest %s sent: %d jobs, %d people", digest.id, len(selection.jobs), len(selection.people)
    )
    return _finish(
        user.id,
        digest.id,
        now,
        "sent",
        jobs=len(selection.jobs),
        people=len(selection.people),
        sent=selection.keys,
    )
