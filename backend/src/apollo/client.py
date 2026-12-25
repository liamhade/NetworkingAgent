"""One call to Apollo's People Enrichment endpoint (https://docs.apollo.io/reference/people-enrichment).

`POST https://api.apollo.io/api/v1/people/match`, key in the `x-api-key` header, matching
parameters in the query string. Only the work email is asked for. The key only ever goes into
that header: it is never logged or put in an exception message.
"""

from dataclasses import dataclass

import requests

from entities import keys

MATCH_URL = "https://api.apollo.io/api/v1/people/match"
TIMEOUT_S = 20


class ApolloError(Exception):
    """A lookup that failed, as opposed to finding no email. Its message is shown to the user."""

    status = 502
    """HTTP status our API answers with (never 401: that would sign the user out)."""
    refused = True
    """Apollo turned the request down, so no credit was spent."""
    message = "Apollo couldn't complete the lookup. Please try again later."

    def __init__(self, message: str = "") -> None:
        super().__init__(message or self.message)


class BadKey(ApolloError):
    message = "Apollo rejected the server's API key."


class NoAccess(ApolloError):
    message = "The server's Apollo key or plan doesn't allow email lookups."


class OutOfCredits(ApolloError):
    status = 503
    message = "The Apollo account is out of credits."


class RateLimited(ApolloError):
    status = 429
    message = "Apollo's rate limit was reached. Try again in a little while."


class TimedOut(ApolloError):
    status = 504
    refused = False
    message = "Apollo took too long to answer. Please try again."


class BadResponse(ApolloError):
    refused = False


@dataclass(frozen=True)
class Query:
    """Everything that is sent to Apollo about a person."""

    name: str
    company: str
    linkedin_url: str = ""

    def params(self) -> dict[str, str]:
        given = {
            "linkedin_url": self.linkedin_url,
            "name": self.name,
            "organization_name": self.company,
        }
        return {key: value for key, value in given.items() if value} | {
            "reveal_personal_emails": "false",
            "reveal_phone_number": "false",
        }


@dataclass(frozen=True)
class Match:
    email: str
    email_status: str
    """Apollo's word for it, e.g. `verified` or `extrapolated`; may be empty."""


def _error_for(response: requests.Response) -> ApolloError:
    code = response.status_code
    # Apollo doesn't document its out-of-credits answer, so go by the wording too.
    if code == 402 or (code in (400, 403, 422) and "credit" in response.text.lower()):
        return OutOfCredits()
    errors = {401: BadKey, 403: NoAccess, 429: RateLimited}
    return errors.get(code, ApolloError)()


def _is_same_person(query: Query, person: dict) -> bool:
    """Reject a match that is probably someone else: their address would be worse than none."""
    wanted = keys.linkedin_profile_slug(query.linkedin_url)
    found = keys.linkedin_profile_slug(str(person.get("linkedin_url") or ""))
    if wanted and found:
        return wanted == found
    return person.get("match_confidence") not in ("low", "none")


def _usable_email(person: dict) -> Match | None:
    email = str(person.get("email") or "").strip()
    status = str(person.get("email_status") or "").strip().lower()
    local, _, domain = email.partition("@")
    if not local or "." not in domain or status == "unavailable":
        return None
    if "not_unlocked" in local.lower():  # Apollo's placeholder for a locked address.
        return None
    return Match(email=email, email_status=status)


def find_email(query: Query, api_key: str) -> Match | None:
    """The person's work email, or None if Apollo has none. Raises `ApolloError`."""
    try:
        response = requests.post(
            MATCH_URL,
            params=query.params(),
            headers={"x-api-key": api_key, "accept": "application/json"},
            timeout=TIMEOUT_S,
        )
    except requests.Timeout:
        raise TimedOut from None
    except requests.RequestException:
        raise BadResponse("Couldn't reach Apollo. Please try again later.") from None
    if not response.ok:
        raise _error_for(response)
    try:
        body = response.json()
    except ValueError:
        raise BadResponse from None
    if not isinstance(body, dict) or not ({"person", "request_id"} & body.keys()):
        raise BadResponse
    person = body.get("person")
    if not isinstance(person, dict) or not _is_same_person(query, person):
        return None
    return _usable_email(person)
