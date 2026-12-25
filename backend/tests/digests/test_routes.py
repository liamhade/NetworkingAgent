"""The digests API, the pause link and the Resend client. Nothing external is called."""

import json
from typing import Any

import pytest
import requests
from fastapi.testclient import TestClient

import config
import mailer
import server
from digests import store
from userdata import accounts, search_configs
from userdata.search_params import SearchParams

USER = "TEST_USER"
DAILY = {"unit": "day", "time": "08:00", "timezone": "America/New_York"}


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(config, "RESEND_API_KEY", "re_test")
    monkeypatch.setattr(config, "DIGEST_FROM_EMAIL", "digest@example.com")
    monkeypatch.setattr(config, "OWNER_EMAIL", "me@example.com")
    accounts.seed()
    return TestClient(server.app)


def saved_search(**params) -> str:
    fields = {"background": "Analyst", "looking_for": "Data roles", **params}
    return search_configs.create(USER, SearchParams(**fields), "NYC data").id


def create(client: TestClient, schedule: dict = DAILY):
    return client.post("/api/digests", json={"config_id": saved_search(), "schedule": schedule})


def test_create_list_change_and_delete(client: TestClient) -> None:
    created = create(client)
    assert created.status_code == 201
    body = created.json()
    assert body["config_name"] == "NYC data"
    assert not {"token", "sent", "run"} & body.keys()

    url = f"/api/digests/{body['id']}"
    weekly = {**DAILY, "unit": "week", "weekdays": [0], "every": 2}
    changed = client.patch(url, json={"schedule": weekly}).json()
    assert changed["schedule"]["every"] == 2
    assert client.patch(url, json={"enabled": False}).json()["enabled"] is False
    assert client.patch(url, json={"enabled": True}).json()["enabled"] is True

    listed = client.get("/api/digests").json()
    assert (listed["available"], listed["email"]) == (True, "me@example.com")
    assert [d["id"] for d in listed["digests"]] == [body["id"]]
    assert client.delete(url).status_code == 204
    assert client.delete(url).status_code == 404


def test_send_now_is_refused_while_running(client: TestClient) -> None:
    url = f"/api/digests/{create(client).json()['id']}/run"
    assert client.post(url).json()["running"] is True
    assert client.post(url).status_code == 409


def test_refusals(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    assert create(client, {**DAILY, "unit": "hour", "every": 1}).status_code == 422
    assert create(client, {**DAILY, "unit": "week"}).status_code == 422
    missing = client.post("/api/digests", json={"config_id": "nope", "schedule": DAILY})
    assert missing.status_code == 404
    empty = {"config_id": saved_search(looking_for=""), "schedule": DAILY}
    assert client.post("/api/digests", json=empty).status_code == 422
    monkeypatch.setattr(config, "MAX_DIGESTS_PER_USER", 1)
    assert create(client).status_code == 201
    assert create(client).status_code == 409


def test_without_email_settings_the_page_is_told_why(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(config, "RESEND_API_KEY", "")
    listed = client.get("/api/digests").json()
    assert listed["available"] is False and "set up" in listed["reason"]
    assert create(client).status_code == 409


def test_digests_need_a_sign_in_but_the_pause_link_does_not(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    create(client)
    token = store.list_digests(USER)[0].token
    monkeypatch.setattr(config, "LOCAL_DEV_MODE", True)
    assert client.get("/api/digests").status_code == 401

    link = f"/unsubscribe/{token}"
    assert "Pause these emails?" in client.get(link).text
    assert store.list_digests(USER)[0].enabled  # Opening the link changes nothing.
    assert client.post(link).status_code == 200
    assert not store.list_digests(USER)[0].enabled
    assert client.post("/unsubscribe/wrong").status_code == 404


def response(status: int, body: dict) -> requests.Response:
    made = requests.Response()
    made.status_code = status
    made._content = json.dumps(body).encode()
    return made


@pytest.mark.parametrize(
    ("status", "name", "retry"),
    [
        (200, "", None),
        (409, "invalid_idempotent_request", None),  # Already sent.
        (409, "concurrent_idempotent_requests", True),
        (429, "rate_limit_exceeded", True),
        (500, "", True),
        (403, "validation_error", False),
    ],
)
def test_resend_answers(monkeypatch: pytest.MonkeyPatch, status, name, retry) -> None:
    calls = []

    def post(url, **kwargs):
        calls.append(kwargs)
        return response(status, {"name": name, "message": "x"})

    monkeypatch.setattr(requests, "post", post)
    email: dict[str, Any] = {
        "to": "a@x.com",
        "subject": "Hi\nBcc: b@x.com",
        "html": "",
        "text": "",
        "key": "k1",
    }
    if retry is None:
        mailer.send(**email)
    else:
        with pytest.raises(mailer.MailError) as caught:
            mailer.send(**email)
        assert caught.value.retry is retry
    assert calls[0]["headers"]["Idempotency-Key"] == "k1"
    assert "\n" not in calls[0]["json"]["subject"]
