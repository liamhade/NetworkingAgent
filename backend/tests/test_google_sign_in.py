"""Google sign-in against a fake Google and a fake Supabase."""

import base64
import hashlib
import json
import logging
import time
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from test_auth import PASSWORD, FakeSupabase, _client, _login, _request
from test_auth import fake as fake  # noqa: F401  (pytest fixture)

import config
from auth import access, google, routes, supabase
from auth.supabase import Session, SupabaseUser

BASE = "https://enishi.example"
EMAIL = "ada@example.com"


def _b64(data: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")


class _Response:
    def __init__(self, status: int, body: dict) -> None:
        self.status_code, self._body, self.text = status, body, str(body)

    def json(self) -> dict:
        return self._body


class FakeGoogle:
    """The token endpoint: answers with an ID token built from `claims`."""

    def __init__(self) -> None:
        self.claims: dict = {}
        self.posted: list[dict] = []
        self.status = 200

    def post(self, url: str, data: dict, timeout: float) -> _Response:
        assert url == google.TOKEN_URL
        self.posted.append(data)
        token = f"{_b64({'alg': 'RS256'})}.{_b64(self.claims)}.signature"
        return _Response(self.status, {"id_token": token})


class Accounts:
    """The Supabase calls only Google sign-in makes, on top of `FakeSupabase`."""

    def __init__(self, fake: FakeSupabase) -> None:  # noqa: F811
        self.fake = fake
        self.links: dict[str, str] = {}
        self.logged_out_others: list[str] = []

    def admin_set_password(self, user_id: str, password: str) -> None:
        self.fake.admin_set_password(user_id, password)
        for store in (self.fake.access, self.fake.refresh_tokens):  # GoTrue ends sessions
            for token in [t for t, u in store.items() if u.id == user_id]:
                del store[token]

    def admin_magic_link_hash(self, email: str) -> str:
        self.links[f"hash-{email}"] = email
        return f"hash-{email}"

    def verify_token_hash(self, token_hash: str) -> Session:
        email = self.links.pop(token_hash)
        return self.fake._session(SupabaseUser(self.fake.passwords[email][0], email))

    def logout_others(self, access_token: str) -> None:
        self.logged_out_others.append(access_token)


@pytest.fixture
def supa(fake: FakeSupabase, monkeypatch: pytest.MonkeyPatch) -> Accounts:  # noqa: F811
    accounts = Accounts(fake)
    for name in (
        "admin_set_password",
        "admin_magic_link_hash",
        "verify_token_hash",
        "logout_others",
    ):
        monkeypatch.setattr(supabase, name, getattr(accounts, name))
    return accounts


@pytest.fixture
def idp(supa: Accounts, monkeypatch: pytest.MonkeyPatch) -> FakeGoogle:
    for name, value in (
        ("GCP_OAUTH_CLIENT_ID", "client-id"),
        ("GCP_OAUTH_SECRET", "client-secret"),
        ("APP_BASE_URL", BASE),
    ):
        monkeypatch.setattr(config, name, value)
    provider = FakeGoogle()
    monkeypatch.setattr(google.requests, "post", provider.post)
    return provider


def _start(client: TestClient) -> dict[str, str]:
    response = client.get("/api/auth/google/start", follow_redirects=False)
    assert response.status_code == 303
    url = urlsplit(response.headers["location"])
    assert f"{url.scheme}://{url.netloc}{url.path}" == google.AUTH_URL
    return {k: v[0] for k, v in parse_qs(url.query).items()}


def _claims(query: dict[str, str], **changes: object) -> dict:
    claims = {
        "iss": "https://accounts.google.com",
        "aud": "client-id",
        "exp": time.time() + 600,
        "nonce": query["nonce"],
        "email": "Ada@Example.com",
        "email_verified": True,
    }
    return claims | changes


def _finish(client: TestClient, idp: FakeGoogle, **changes: object):
    query = _start(client)
    idp.claims = _claims(query, **changes)
    return client.get(
        "/api/auth/google/callback",
        params={"code": "the-code", "state": query["state"]},
        follow_redirects=False,
    )


def test_button_shows_only_when_configured(idp: FakeGoogle, monkeypatch) -> None:
    client = _client()
    url = client.get("/api/auth/config").json()["google_url"]
    assert url == f"{BASE}/api/auth/google/start"
    monkeypatch.setattr(config, "GCP_OAUTH_SECRET", "")
    assert client.get("/api/auth/config").json()["google_url"] == ""
    assert client.get("/api/auth/google/start").status_code == 404
    assert client.get("/api/auth/google/callback").status_code == 404


def test_hidden_in_local_dev_mode(idp: FakeGoogle, monkeypatch) -> None:
    monkeypatch.setattr(config, "LOCAL_DEV_MODE", True)
    assert _client().get("/api/auth/config").json()["google_url"] == ""
    assert _client().get("/api/auth/google/start").status_code == 404


def test_start_sends_state_nonce_and_pkce(idp: FakeGoogle) -> None:
    client = _client()
    response = client.get("/api/auth/google/start", follow_redirects=False)
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "max-age=600" in cookie
    query = _start(client)
    assert query["scope"] == "openid email profile"
    assert query["redirect_uri"] == f"{BASE}/api/auth/google/callback"
    assert query["code_challenge_method"] == "S256"
    assert query["state"] and query["nonce"]


def test_new_person_gets_an_account_but_no_access(idp: FakeGoogle, fake: FakeSupabase) -> None:  # noqa: F811
    client = _client()
    response = _finish(client, idp)
    assert response.status_code == 303
    assert response.headers["location"] == "/"
    assert {"na_access", "na_refresh"} <= set(response.cookies.keys())
    assert client.get("/api/me").json()["access"] == "none"
    assert (entry := access.get(EMAIL)) and entry.google_verified_at and entry.status is None
    assert len(fake.passwords[EMAIL][1]) >= 32

    verifier = idp.posted[0]["code_verifier"]
    assert idp.posted[0]["client_secret"] == "client-secret"
    assert len(verifier) >= 43  # RFC 7636


def test_pkce_challenge_matches_the_verifier(idp: FakeGoogle) -> None:
    client = _client()
    query = _start(client)
    idp.claims = _claims(query)
    client.get("/api/auth/google/callback", params={"code": "c", "state": query["state"]})
    digest = hashlib.sha256(idp.posted[0]["code_verifier"].encode()).digest()
    assert query["code_challenge"] == base64.urlsafe_b64encode(digest).decode().rstrip("=")


@pytest.mark.parametrize("status", ["approved", "owner"])
def test_approved_password_accounts_keep_id_and_password(
    idp: FakeGoogle,
    fake: FakeSupabase,  # noqa: F811
    supa: Accounts,
    monkeypatch: pytest.MonkeyPatch,
    status: str,
) -> None:
    if status == "owner":
        monkeypatch.setattr(config, "OWNER_EMAIL", EMAIL)
    else:
        access.approve(EMAIL)
    old = _client()
    assert _request(old, EMAIL).status_code == 200

    client = _client()
    _finish(client, idp)
    assert client.get("/api/me").json()["id"] == "user-1"
    assert fake.passwords[EMAIL] == ("user-1", PASSWORD)
    assert old.get("/api/me").status_code == 200
    assert supa.logged_out_others == []
    assert (entry := access.get(EMAIL)) and entry.google_verified_at


@pytest.mark.parametrize("requested", [False, True])
def test_someone_elses_password_stops_working(
    idp: FakeGoogle,
    fake: FakeSupabase,  # noqa: F811
    supa: Accounts,
    requested: bool,
) -> None:
    attacker = _client()
    _request(attacker, EMAIL)  # registers the victim's address
    if requested:
        attacker.post("/api/access/request")
    assert attacker.get("/api/me").status_code == 403

    victim = _client()
    _finish(victim, idp)
    assert fake.passwords[EMAIL][1] != PASSWORD
    assert len(supa.logged_out_others) == 1
    access.approve(EMAIL)
    assert victim.get("/api/me").json()["id"] == "user-1"
    assert attacker.get("/api/me").status_code == 401  # session ended
    assert _login(_client(), EMAIL).status_code == 401  # password replaced


def test_later_google_sign_ins_leave_the_password_alone(
    idp: FakeGoogle,
    fake: FakeSupabase,  # noqa: F811
) -> None:
    _finish(_client(), idp)
    fake.admin_set_password("user-1", "set-by-the-owner")
    _finish(_client(), idp)
    assert fake.passwords[EMAIL][1] == "set-by-the-owner"


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"email_verified": False}, "unverified"),
        ({"email_verified": "false"}, "unverified"),
        ({"email": ""}, "unverified"),
        ({"nonce": "other"}, "failed"),
        ({"aud": "someone-elses-client"}, "failed"),
        ({"iss": "https://evil.example"}, "failed"),
        ({"exp": 1}, "failed"),
    ],
)
def test_bad_id_tokens_sign_nobody_in(
    idp: FakeGoogle,
    fake: FakeSupabase,  # noqa: F811
    changes: dict,
    code: str,
) -> None:
    client = _client()
    response = _finish(client, idp, **changes)
    assert response.headers["location"] == f"/?signin_error={code}"
    assert "na_access" not in response.cookies
    assert fake.passwords == {} and access.list_all() == []


@pytest.mark.parametrize("state", ["", "wrong", "\u00e9"])
def test_state_must_match_this_browsers_cookie(idp: FakeGoogle, state: str) -> None:
    client = _client()
    idp.claims = _claims(_start(client))
    response = client.get(
        "/api/auth/google/callback",
        params={"code": "c", "state": state},
        follow_redirects=False,
    )
    assert response.headers["location"] == "/?signin_error=expired"
    assert idp.posted == []


def test_a_callback_without_the_cookie_is_refused(idp: FakeGoogle) -> None:
    query = _start(_client())
    response = _client().get(
        "/api/auth/google/callback",
        params={"code": "c", "state": query["state"]},
        follow_redirects=False,
    )
    assert response.headers["location"] == "/?signin_error=expired"
    assert idp.posted == []


@pytest.mark.parametrize(
    ("error", "code"), [("access_denied", "cancelled"), ("<script>", "failed")]
)
def test_google_errors_become_fixed_codes(idp: FakeGoogle, error: str, code: str) -> None:
    client = _client()
    query = _start(client)
    response = client.get(
        "/api/auth/google/callback",
        params={"error": error, "state": query["state"], "next": "https://evil.example"},
        follow_redirects=False,
    )
    assert response.headers["location"] == f"/?signin_error={code}"
    assert 'na_google=""' in response.headers["set-cookie"]


def test_failures_at_google_or_supabase_return_to_sign_in(
    idp: FakeGoogle, monkeypatch: pytest.MonkeyPatch
) -> None:
    idp.status = 400
    assert _finish(_client(), idp).headers["location"] == "/?signin_error=failed"
    idp.status = 200

    def down(email: str) -> str:
        raise supabase.AuthError(502, "down")

    monkeypatch.setattr(supabase, "admin_magic_link_hash", down)
    assert _finish(_client(), idp).headers["location"] == "/?signin_error=failed"
    assert access.get(EMAIL) is None  # nothing recorded


def test_codes_and_state_are_kept_out_of_the_access_log() -> None:
    args = ("ip", "GET", "/api/auth/google/callback?state=abc&code=4%2Fsecret", "1.1", 303)
    record = logging.LogRecord("uvicorn.access", 20, __file__, 1, "%s %s %s %s %s", args, None)
    routes.RedactSecrets().filter(record)
    assert "secret" not in record.getMessage() and "abc" not in record.getMessage()


def test_supabase_link_and_verify_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    """The request and response shapes of GoTrue's `generate_link` and `verify`."""
    monkeypatch.setattr(config, "SUPABASE_URL", "https://example.supabase.co")
    calls: list[tuple[str, dict]] = []
    answers = [
        {"id": "u1", "email": EMAIL, "hashed_token": "h"},
        {
            "access_token": "a",
            "refresh_token": "r",
            "expires_in": 3600,
            "user": {"id": "u1", "email": EMAIL},
        },
    ]

    def post(url: str, **kwargs: dict) -> _Response:
        calls.append((url.rsplit("/auth/v1/", 1)[1], kwargs["json"]))
        return _Response(200, answers.pop(0))

    monkeypatch.setattr(supabase.requests, "post", post)
    signed_in = supabase.verify_token_hash(supabase.admin_magic_link_hash(EMAIL))
    assert signed_in.user == SupabaseUser("u1", EMAIL)
    assert calls == [
        ("admin/generate_link", {"type": "magiclink", "email": EMAIL}),
        ("verify", {"type": "magiclink", "token_hash": "h"}),
    ]
