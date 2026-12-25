"""The email lookup API."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

import config
from apollo import client, service, store
from auth import session
from userdata import accounts

router = APIRouter()
CurrentUser = Annotated[accounts.User, Depends(session.current_user)]


class Emails(BaseModel):
    available: bool
    """False when the server has no Apollo key: the page hides "Get email"."""
    results: dict[str, store.EmailResult]
    """Earlier lookups, by person key."""


class LookupRequest(BaseModel):
    key: str = Field(min_length=1, max_length=2000)
    """A person's `key` from the user's own search results."""


@router.get("/api/emails")
def list_emails(user: CurrentUser) -> Emails:
    return Emails(available=bool(config.APOLLO_API_KEY), results=store.get_results(user.id))


@router.post("/api/emails/lookup")
def lookup_email(body: LookupRequest, user: CurrentUser) -> store.EmailResult:
    """Find one person's work email. Can spend an Apollo credit."""
    try:
        return service.lookup(user.id, body.key)
    except service.NotConfigured as exc:
        raise HTTPException(409, "Email lookup isn't set up on this server.") from exc
    except service.UnknownPerson as exc:
        raise HTTPException(404, "That person isn't in your saved searches.") from exc
    except service.DailyLimit as exc:
        limit = config.APOLLO_MAX_LOOKUPS_PER_DAY
        raise HTTPException(
            429, f"You've reached today's limit of {limit} email lookups. Try again tomorrow."
        ) from exc
    except client.ApolloError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
