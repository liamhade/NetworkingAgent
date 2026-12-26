"""Google sign-in: the authorization-code flow, then a Supabase session for the verified email.

The backend talks to Google itself (Supabase's Google provider stays off). Plan:
`docs/google-sign-in/plan.md`. Docs:
https://developers.google.com/identity/openid-connect/openid-connect
"""

import base64
import hashlib
import json
import logging
import secrets
import time
from typing import Any, NamedTuple
from urllib.parse import urlencode

import requests

import config

from . import access, passwords, session, supabase

log = logging.getLogger(__name__)

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
ISSUERS = ("https://accounts.google.com", "accounts.google.com")
CALLBACK_PATH = "/api/auth/google/callback"
TIMEOUT_S = 10.0


class GoogleError(Exception):
    """Sign-in failed; `code` is one the sign-in page has a message for."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code


class Flow(NamedTuple):
    """What one sign-in attempt must remember, in the browser's short-lived cookie."""

    state: str
    verifier: str
    nonce: str


def configured() -> bool:
    return bool(
        config.accounts_active()
        and config.GCP_OAUTH_CLIENT_ID
        and config.GCP_OAUTH_SECRET
        and config.APP_BASE_URL
    )


def new_flow() -> Flow:
    return Flow(secrets.token_urlsafe(24), secrets.token_urlsafe(48), secrets.token_urlsafe(24))


def _redirect_uri() -> str:
    return f"{config.APP_BASE_URL}{CALLBACK_PATH}"


def authorization_url(flow: Flow) -> str:
    digest = hashlib.sha256(flow.verifier.encode()).digest()
    query = {
        "client_id": config.GCP_OAUTH_CLIENT_ID,
        "response_type": "code",
        "redirect_uri": _redirect_uri(),
        "scope": "openid email",  # nothing else about the person is needed or kept
        "state": flow.state,
        "nonce": flow.nonce,
        "code_challenge": base64.urlsafe_b64encode(digest).decode().rstrip("="),
        "code_challenge_method": "S256",
        "prompt": "select_account",
    }
    return f"{AUTH_URL}?{urlencode(query)}"


def _claims(id_token: str) -> dict[str, Any]:
    """The token's payload. No signature check: it came straight from Google's token endpoint
    over TLS, which Google's docs accept instead."""
    payload = id_token.split(".")[1]
    data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    if not isinstance(data, dict):
        raise ValueError("not an object")
    return data


def _exchange(code: str, flow: Flow) -> dict[str, Any]:
    response = requests.post(
        TOKEN_URL,
        data={
            "grant_type": "authorization_code",
            "code": code,
            "client_id": config.GCP_OAUTH_CLIENT_ID,
            "client_secret": config.GCP_OAUTH_SECRET,
            "redirect_uri": _redirect_uri(),
            "code_verifier": flow.verifier,
        },
        timeout=TIMEOUT_S,
    )
    if response.status_code != 200:
        raise GoogleError("failed", f"token endpoint returned {response.status_code}")
    try:
        return _claims(response.json()["id_token"])
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise GoogleError("failed", "unreadable ID token") from exc


def verified_email(code: str, flow: Flow) -> str:
    """Exchange the code and return the address Google says the person owns."""
    claims = _exchange(code, flow)
    expires = claims.get("exp")
    if (
        claims.get("iss") not in ISSUERS
        or claims.get("aud") != config.GCP_OAUTH_CLIENT_ID
        or not isinstance(expires, (int, float))
        or expires <= time.time()
        or claims.get("nonce") != flow.nonce
    ):
        raise GoogleError("failed", "ID token failed validation")
    email = claims.get("email")
    if (
        claims.get("email_verified") not in (True, "true")
        or not isinstance(email, str)
        or not email
    ):
        raise GoogleError("unverified")
    return access.normalize(email)


def _account(email: str) -> tuple[supabase.SupabaseUser, bool]:
    """The Supabase account for `email`, made if missing. True: it already existed."""
    found = supabase.admin_find_user(email)
    if found is not None:
        return found, True
    try:
        return supabase.admin_create_user(email, secrets.token_urlsafe(32)), False
    except supabase.AuthError as exc:
        if exc.status != 409 or (found := supabase.admin_find_user(email)) is None:
            raise
        return found, True


def _may_be_someone_elses(user: supabase.SupabaseUser, email: str) -> bool:
    """An account nobody has proven is theirs and the owner hasn't approved: whoever made it
    may not own the address."""
    if access.status_of(user.id, email) == "approved":
        return False
    entry = access.get(email)
    return entry is None or entry.google_verified_at is None or entry.user_id != user.id


def sign_in(email: str) -> supabase.Session:
    """A Supabase session for a Google-verified address, keeping the existing account.

    Before the first Google sign-in, someone else could have registered this address with a
    password of their own. Unless the account is approved, that password is replaced (which
    ends its sessions) before the real owner of the address uses it.
    """
    user, existed = _account(email)
    take_over = existed and _may_be_someone_elses(user, email)
    if take_over:
        supabase.admin_set_password(user.id, passwords.temporary_password() * 3)
        session.forget_user(user.id)
        log.info("Replaced the unverified password of account %s", user.id)
    new_session = supabase.verify_token_hash(supabase.admin_magic_link_hash(email))
    if new_session.user.id != user.id:
        raise GoogleError("failed", "Supabase signed in a different account")
    if take_over:
        supabase.logout_others(new_session.access_token)
    access.record_google_verification(email, user.id)
    return new_session
