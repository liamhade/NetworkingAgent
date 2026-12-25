"""When a lookup is made: only for the user's own saved people, once each, within a daily cap."""

import logging
import threading
from collections import defaultdict
from datetime import UTC, datetime

import config
from apollo import client, store
from entities import catalog, keys
from schemas import PersonEntity
from userdata import history

log = logging.getLogger(__name__)

# One lookup at a time per user, so a double click can't spend two credits. Enough because the
# app runs as a single process (docs/deploy/README.md).
_user_locks: defaultdict[str, threading.Lock] = defaultdict(threading.Lock)


class NotConfigured(Exception):
    pass


class UnknownPerson(Exception):
    pass


class DailyLimit(Exception):
    pass


def _saved_person(user_id: str, key: str) -> PersonEntity:
    people = catalog.people(history.load_searches(user_id, only_done=True))
    for person in people:
        if person.key == key:
            return person
    raise UnknownPerson


def _query(person: PersonEntity) -> client.Query:
    slug = keys.linkedin_profile_slug(person.profile_url)
    return client.Query(
        name=person.name,
        company=person.company,
        linkedin_url=f"https://www.linkedin.com/in/{slug}" if slug else "",
    )


def _ask_apollo(user_id: str, person: PersonEntity) -> client.Match | None:
    if not store.reserve_lookup(user_id, config.APOLLO_MAX_LOOKUPS_PER_DAY):
        raise DailyLimit
    try:
        return client.find_email(_query(person), config.APOLLO_API_KEY)
    except client.ApolloError as exc:
        if exc.refused:
            store.refund_lookup(user_id)
        log.warning("Apollo lookup failed: %s", type(exc).__name__)
        raise


def lookup(user_id: str, key: str) -> store.EmailResult:
    """The saved result for this person, else one Apollo lookup, which is then saved."""
    with _user_locks[user_id]:
        saved = store.get_results(user_id).get(key)
        if saved:
            return saved
        if not config.APOLLO_API_KEY:
            raise NotConfigured
        match = _ask_apollo(user_id, _saved_person(user_id, key))
        result = store.EmailResult(
            status="found" if match else "not_found",
            email=match.email if match else "",
            email_status=match.email_status if match else "",
            looked_up_at=datetime.now(UTC),
        )
        store.save_result(user_id, key, result)
        return result
