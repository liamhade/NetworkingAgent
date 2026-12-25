"""Requesting access, the email to the owner and its Confirm / Deny links (fakes only)."""

import json
import logging
import re
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from test_auth import FakeSupabase, _client, _request
from test_auth import fake as fake  # noqa: F401  (pytest fixture)

import config
import mailer
from auth import access, access_requests, routes

OWNER = "owner@example.com"
INBOX = "inbox@example.com"
BASE = "https://enishi.example"
PATH = access_requests.DECISION_PATH


@pytest.fixture
def outbox(fake: FakeSupabase, monkeypatch: pytest.MonkeyPatch) -> list[dict]:  # noqa: F811
    for name, value in (
        ("OWNER_EMAIL", OWNER),
        ("PERMISSION_REQUEST_RECIPIENT", INBOX),
        ("APP_BASE_URL", BASE),
        ("RESEND_API_KEY", "re_test"),
        ("DIGEST_FROM_EMAIL", "Enishi <digest@example.com>"),
    ):
        monkeypatch.setattr(config, name, value)
    sent: list[dict] = []
    monkeypatch.setattr(mailer, "send", lambda **message: sent.append(message))
    return sent


def _account(email: str = "new@x.com") -> TestClient:
    client = _client()
    assert _request(client, email).status_code == 200
    return client


def _links(message: dict) -> dict[str, str]:
    """{action: token} from an email's text."""
    urls = re.findall(rf"{BASE}{PATH}\?\S+", message["text"])
    queries = [parse_qs(urlsplit(url).query) for url in urls]
    return {q["action"][0]: q["token"][0] for q in queries}


def _requested(outbox: list[dict], email: str = "new@x.com") -> tuple[TestClient, str]:
    client = _account(email)
    assert client.post("/api/access/request").status_code == 200
    return client, _links(outbox[-1])["confirm"]


def _decide(token: str, action: str):
    return _client().post(PATH, data={"token": token, "action": action})


def _later(monkeypatch: pytest.MonkeyPatch, delta: timedelta) -> None:
    then = access.now() + delta
    monkeypatch.setattr(access, "now", lambda: then)


def test_request_emails_the_owner_once(outbox: list[dict]) -> None:
    client = _account()
    state = client.post("/api/access/request").json()
    assert (state["status"], state["emailed"], state["problem"]) == ("pending", True, "")
    assert state["resend_at"]
    assert client.post("/api/access/request").json()["emailed"] is True
    assert client.get("/api/access").json()["status"] == "pending"

    [message] = outbox
    assert message["to"] == INBOX
    assert "new@x.com" in message["subject"]
    assert "UNVERIFIED" in message["text"]
    links = _links(message)
    assert set(links) == {"confirm", "deny"}
    stored = (config.DATABASE_DIR / "access.json").read_text(encoding="utf-8")
    assert links["confirm"] not in stored  # only its hash


def test_email_says_when_google_verified_the_address(outbox: list[dict]) -> None:
    client = _account()
    access.record_google_verification("new@x.com", "user-1")
    client.post("/api/access/request")
    assert "Google has verified" in outbox[0]["text"]
    assert "UNVERIFIED" not in outbox[0]["html"]


def test_resend_after_the_cooldown_replaces_the_link(
    outbox: list[dict], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, old = _requested(outbox)
    _later(monkeypatch, access_requests.COOLDOWN + timedelta(minutes=1))
    client.post("/api/access/request")
    assert len(outbox) == 2
    assert _decide(old, "confirm").status_code == 404
    assert _decide(_links(outbox[-1])["confirm"], "confirm").status_code == 200


def test_links_follow_app_base_url_not_the_host_header(outbox: list[dict]) -> None:
    client = _account()
    client.post("/api/access/request", headers={"Host": "evil.example"})
    assert "evil.example" not in outbox[0]["html"] + outbox[0]["text"]


@pytest.mark.parametrize(
    "setting", ["PERMISSION_REQUEST_RECIPIENT", "APP_BASE_URL", "RESEND_API_KEY"]
)
def test_unconfigured_email_is_reported_and_the_request_kept(
    outbox: list[dict], monkeypatch: pytest.MonkeyPatch, setting: str
) -> None:
    monkeypatch.setattr(config, setting, "")
    client = _account()
    state = client.post("/api/access/request").json()
    assert (state["status"], state["emailed"]) == ("pending", False)
    assert state["problem"] == access_requests.NOT_SENT
    assert outbox == []
    assert [(e.email, e.status) for e in access.list_all()] == [("new@x.com", "pending")]


def test_failed_send_can_be_retried_at_once(
    outbox: list[dict], monkeypatch: pytest.MonkeyPatch
) -> None:
    send = mailer.send

    def broken(**message: object) -> None:
        raise mailer.MailError("down", retry=True)

    monkeypatch.setattr(mailer, "send", broken)
    client = _account()
    assert client.post("/api/access/request").json()["emailed"] is False
    monkeypatch.setattr(mailer, "send", send)
    assert client.post("/api/access/request").json()["emailed"] is True
    assert len(outbox) == 1


def test_request_emails_are_capped_per_day(
    outbox: list[dict], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(access_requests, "DAILY_CAP", 1)
    _requested(outbox, "a@x.com")
    second = _account("b@x.com").post("/api/access/request").json()
    assert second["problem"] == access_requests.TOO_MANY
    assert len(outbox) == 1
    assert (entry := access.get("b@x.com")) and entry.status == "pending"


def test_get_changes_nothing_and_sets_safe_headers(outbox: list[dict]) -> None:
    client, token = _requested(outbox)
    for action in ("confirm", "deny"):
        page = _client().get(PATH, params={"token": token, "action": action})
        assert page.status_code == 200
        assert "new@x.com" in page.text and 'method="post"' in page.text
        assert page.headers["referrer-policy"] == "no-referrer"
        assert page.headers["cache-control"] == "no-store"
        assert page.headers["x-frame-options"] == "DENY"
        assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    assert (entry := access.get("new@x.com")) and entry.status == "pending"
    assert client.get("/api/me").status_code == 403


def test_confirm_lets_them_in_and_works_once(outbox: list[dict]) -> None:
    client, token = _requested(outbox)
    assert "Access given" in _decide(token, "confirm").text
    assert client.get("/api/me").status_code == 200
    for action in ("confirm", "deny"):
        again = _decide(token, action)
        assert again.status_code == 404
        assert "no longer works" in again.text
    assert client.get("/api/me").status_code == 200


def test_deny_keeps_them_out_and_they_cannot_ask_again(
    outbox: list[dict], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, token = _requested(outbox)
    assert "Request denied" in _decide(token, "deny").text
    _later(monkeypatch, access_requests.COOLDOWN * 3)
    assert client.post("/api/access/request").json()["status"] == "denied"
    assert len(outbox) == 1
    assert client.get("/api/me").json()["access"] == "denied"


@pytest.mark.parametrize("token", ["", "nonsense", "x" * 43])
def test_unknown_or_tampered_tokens_do_nothing(outbox: list[dict], token: str) -> None:
    _, real = _requested(outbox)
    for bad in (token, real[:-1], real + "a"):
        assert _decide(bad, "confirm").status_code == 404
        assert _client().get(PATH, params={"token": bad}).status_code == 404
    assert _decide(real, "approve-please").status_code == 404
    assert (entry := access.get("new@x.com")) and entry.status == "pending"


def test_expired_links_do_nothing(outbox: list[dict], monkeypatch: pytest.MonkeyPatch) -> None:
    _, token = _requested(outbox)
    _later(monkeypatch, access_requests.LINK_TTL + timedelta(seconds=1))
    assert _client().get(PATH, params={"token": token}).status_code == 404
    assert "no longer works" in _decide(token, "deny").text
    assert (entry := access.get("new@x.com")) and entry.status == "pending"


@pytest.mark.parametrize("manual", [access.approve, access.deny])
def test_a_manual_decision_supersedes_the_link(outbox: list[dict], manual) -> None:
    _, token = _requested(outbox)
    status = manual("new@x.com").status
    assert _decide(token, "confirm").status_code == 404
    assert _decide(token, "deny").status_code == 404
    assert (entry := access.get("new@x.com")) and entry.status == status


def test_the_owner_cannot_be_denied_by_link(outbox: list[dict]) -> None:
    _, token = _requested(outbox)
    data = json.loads((config.DATABASE_DIR / "access.json").read_text(encoding="utf-8"))
    data[OWNER] = data.pop("new@x.com") | {"email": OWNER}
    (config.DATABASE_DIR / "access.json").write_text(json.dumps(data), encoding="utf-8")
    assert _decide(token, "deny").status_code == 404
    assert (entry := access.get(OWNER)) and entry.status == "pending"


def test_email_and_pages_escape_the_address(outbox: list[dict]) -> None:
    email = '<img/src=x>"@x.com'
    _, token = _requested(outbox, email)
    page = _client().get(PATH, params={"token": token, "action": "confirm"})
    for html in (outbox[0]["html"], page.text, _decide(token, "confirm").text):
        assert "<img" not in html
        assert "&lt;img" in html


def test_access_log_redacts_secrets() -> None:
    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        '%s - "%s %s HTTP/%s" %d',
        ("1.2.3.4", "GET", f"{PATH}?token=sekret&action=deny", "1.1", 200),
        None,
    )
    assert any(
        isinstance(f, routes.RedactSecrets) for f in logging.getLogger("uvicorn.access").filters
    )
    routes.RedactSecrets().filter(record)
    message = record.getMessage()
    assert "sekret" not in message
    assert f"{PATH}?token=[redacted]&action=deny" in message
