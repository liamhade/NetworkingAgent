import json
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
import requests
from fastapi.testclient import TestClient

import config
from apollo import client, service, store
from schemas import CompanyResult, PersonResult, SearchRequest, SearchResults
from server import app
from userdata import history

JANE = "person:linkedin:jane-doe"
SAM = "person:name:sam roe|acme"
FOUND = {
    "email": "jane@acme.com",
    "email_status": "verified",
    "linkedin_url": "http://www.linkedin.com/in/jane-doe",
    "match_confidence": "high",
}


class FakeApollo:
    """Stands in for `requests.post`; records what was sent."""

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.status = 200
        self.body: object = {"request_id": 1, "person": FOUND}
        self.error: Exception | None = None
        self.gate = threading.Event()
        self.gate.set()

    def __call__(self, url, **kwargs):
        self.calls.append({"url": url, **kwargs})
        assert self.gate.wait(5)
        if self.error:
            raise self.error
        response = requests.Response()
        response.status_code = self.status
        response._content = json.dumps(self.body).encode()
        return response


@pytest.fixture
def apollo(monkeypatch: pytest.MonkeyPatch) -> FakeApollo:
    fake = FakeApollo()
    monkeypatch.setattr(client.requests, "post", fake)
    monkeypatch.setattr(config, "APOLLO_API_KEY", "secret-key")
    return fake


@pytest.fixture
def api() -> TestClient:
    people = [
        PersonResult(
            name="Jane Doe",
            title="Engineer",
            profile_url="https://uk.linkedin.com/in/Jane-Doe/?trk=x",
            alignment="private reason",
        ),
        PersonResult(name="Sam Roe", title="", profile_url="", alignment=""),
    ]
    company = CompanyResult(
        name="Acme", url="", description="", alignment="", jobs=[], people=people
    )
    history.save_search(
        "TEST_USER",
        SearchRequest(background="secret background", location="NYC", looking_for="jobs"),
        SearchResults(summary="", companies=[company]),
    )
    return TestClient(app)


def lookup(api: TestClient, key: str = JANE):
    return api.post("/api/emails/lookup", json={"key": key})


def test_sends_only_what_identifies_the_person(api, apollo) -> None:
    response = lookup(api)
    assert response.status_code == 200
    assert response.json()["email"] == "jane@acme.com"
    [call] = apollo.calls
    assert call["url"] == "https://api.apollo.io/api/v1/people/match"
    assert call["headers"]["x-api-key"] == "secret-key"
    assert call["params"] == {
        "linkedin_url": "https://www.linkedin.com/in/jane-doe",
        "name": "Jane Doe",
        "organization_name": "Acme",
        "reveal_personal_emails": "false",
        "reveal_phone_number": "false",
    }
    assert "secret-key" not in response.text


def test_found_email_is_kept_and_never_paid_for_twice(api, apollo) -> None:
    lookup(api)
    lookup(api)
    assert len(apollo.calls) == 1
    listed = api.get("/api/emails").json()
    assert listed["available"] is True
    assert listed["results"][JANE]["email"] == "jane@acme.com"
    assert store.get_results("OTHER_USER") == {}


def test_saved_emails_show_without_a_key(api, apollo, monkeypatch) -> None:
    lookup(api)
    monkeypatch.setattr(config, "APOLLO_API_KEY", "")
    listed = api.get("/api/emails").json()
    assert listed["available"] is False
    assert JANE in listed["results"]
    assert lookup(api).status_code == 200
    assert lookup(api, SAM).status_code == 409
    assert len(apollo.calls) == 1


def test_only_the_users_own_people_can_be_looked_up(api, apollo) -> None:
    assert lookup(api, "person:linkedin:someone-else").status_code == 404
    assert apollo.calls == []


@pytest.mark.parametrize(
    "person",
    [
        None,
        FOUND | {"email": None},
        FOUND | {"email": "email_not_unlocked@domain.com"},
        FOUND | {"email_status": "unavailable"},
        FOUND | {"linkedin_url": "http://www.linkedin.com/in/another-jane"},
    ],
)
def test_no_usable_email_is_remembered_as_not_found(api, apollo, person) -> None:
    apollo.body = {"request_id": 1, "person": person}
    assert lookup(api).json()["status"] == "not_found"
    assert lookup(api).json()["status"] == "not_found"
    assert len(apollo.calls) == 1


@pytest.mark.parametrize(("confidence", "status"), [("low", "not_found"), ("high", "found")])
def test_name_only_match_needs_confidence(api, apollo, confidence, status) -> None:
    apollo.body = {"request_id": 1, "person": FOUND | {"match_confidence": confidence}}
    assert lookup(api, SAM).json()["status"] == status
    assert "linkedin_url" not in apollo.calls[0]["params"]


def test_not_found_expires(api, apollo) -> None:
    old = datetime.now(UTC) - timedelta(days=store.NOT_FOUND_DAYS + 1)
    store.save_result("TEST_USER", JANE, store.EmailResult(status="not_found", looked_up_at=old))
    assert JANE not in api.get("/api/emails").json()["results"]
    assert lookup(api).json()["status"] == "found"


@pytest.mark.parametrize(
    ("status", "body", "expected", "words"),
    [
        (401, {}, 502, "API key"),
        (403, {}, 502, "plan"),
        (422, {"error": "You have insufficient credits."}, 503, "out of credits"),
        (429, {}, 429, "rate limit"),
        (500, {}, 502, "couldn't complete"),
        (200, {"error": "odd"}, 502, "couldn't complete"),
    ],
)
def test_failures_are_explained_and_not_cached(api, apollo, status, body, expected, words) -> None:
    apollo.status, apollo.body = status, body
    response = lookup(api)
    assert response.status_code == expected
    assert words in response.json()["detail"]
    assert store.get_results("TEST_USER") == {}
    apollo.status, apollo.body = 200, {"request_id": 1, "person": FOUND}
    assert lookup(api).json()["status"] == "found"


def test_timeout(api, apollo) -> None:
    apollo.error = requests.Timeout("secret-key")
    response = lookup(api)
    assert response.status_code == 504
    assert "secret-key" not in response.text
    assert store.get_results("TEST_USER") == {}


def test_daily_cap(api, apollo, monkeypatch) -> None:
    monkeypatch.setattr(config, "APOLLO_MAX_LOOKUPS_PER_DAY", 1)
    lookup(api)
    response = lookup(api, SAM)
    assert response.status_code == 429
    assert "limit of 1" in response.json()["detail"]
    assert len(apollo.calls) == 1
    assert lookup(api).status_code == 200  # Saved results stay free.


@pytest.mark.parametrize(("status", "error", "used"), [(429, None, 0), (200, requests.Timeout, 1)])
def test_only_refused_requests_are_refunded(api, apollo, monkeypatch, status, error, used) -> None:
    monkeypatch.setattr(config, "APOLLO_MAX_LOOKUPS_PER_DAY", 1)
    apollo.status, apollo.error = status, error and error()
    lookup(api)
    assert store.reserve_lookup("TEST_USER", 1) is (used == 0)


def test_simultaneous_clicks_spend_once(api, apollo) -> None:
    apollo.gate.clear()
    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(service.lookup, "TEST_USER", JANE) for _ in range(2)]
        threading.Timer(0.3, apollo.gate.set).start()
        results = [future.result(timeout=5) for future in futures]
    assert results[0] == results[1]
    assert len(apollo.calls) == 1
