"""Lookups for tests that expect the thing to be there: they fail clearly if it isn't."""

from schemas import AgentEvent, SavedSearch, TraceStep
from search_runs import attach
from userdata import history


def saved_search(user_id: str, search_id: str) -> SavedSearch:
    record = history.get_search(user_id, search_id)
    assert record is not None, f"{user_id} has no search {search_id}"
    return record


def saved_trace(search_id: str) -> list[TraceStep]:
    """The trace of one of TEST_USER's searches."""
    trace = saved_search("TEST_USER", search_id).trace
    assert trace is not None, f"search {search_id} has no trace"
    return trace


def replay(user_id: str, search_id: str) -> list[AgentEvent]:
    """Every event of a finished search, as a late follower gets them."""
    events: list[AgentEvent] = []
    for event in attach(user_id, search_id) or []:
        assert event is not None, "a finished search sends no keep-alives"
        events.append(event)
    return events
