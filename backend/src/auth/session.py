"""Sessions in HttpOnly cookies, and who is making each request.

`SessionMiddleware` reads the cookies on every `/api` request (except `/api/auth/*`, which
set them), finds the signed-in Supabase user, checks the owner approved them (`access`),
refreshes an expired access token with the refresh cookie, and re-sets the cookies on the
response. It is middleware, not a dependency, because a dependency can't add cookies to a
`StreamingResponse`.
`current_user` is the FastAPI dependency the endpoints use.

A signed-in user the owner hasn't approved is refused (403, with their `access` status) on
every path but `OPEN_TO_UNAPPROVED`, and kept in a slot of their own that only `account_user`
reads, so no other dependency can ever return them.
"""

import hashlib
import threading
import time
from typing import Any, NoReturn

import anyio
from fastapi import HTTPException, Request
from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

import config
from userdata import accounts

from . import access, supabase
from .supabase import AuthError, Session, SupabaseUser

ACCESS_COOKIE = "na_access"
REFRESH_COOKIE = "na_refresh"
DEV_COOKIE = "na_dev"
"""`LOCAL_DEV_MODE`: signed in as TEST_USER (set by any sign-in)."""
DEV_USER = SupabaseUser(id=accounts.TEST_USER_ID, email="")
"""Stands for TEST_USER in the request state while `LOCAL_DEV_MODE` is on."""
_LOOPBACK = {"127.0.0.1", "::1", "localhost", "testclient"}
REFRESH_MAX_AGE_S = 30 * 24 * 3600
VERIFIED_TTL_S = 60.0
"""How long a checked access token is trusted before asking Supabase again."""

_STATE_KEY = "auth_user"
_UNAPPROVED_KEY = "auth_unapproved_user"
OPEN_TO_UNAPPROVED = frozenset({"/api/health", "/api/access", "/api/access/request"})
NOT_APPROVED = {
    "none": "You don't have access yet.",
    "pending": "Your access request is waiting for approval.",
    "denied": "Your access request wasn't approved.",
}
_verified: dict[str, tuple[float, SupabaseUser]] = {}
_verified_lock = threading.Lock()


def _token_key(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def user_for_token(token: str) -> SupabaseUser | None:
    """The user behind an access token (cached for `VERIFIED_TTL_S`), or None."""
    key = _token_key(token)
    now = time.monotonic()
    with _verified_lock:
        hit = _verified.get(key)
        if hit is not None and hit[0] > now:
            return hit[1]
    user = supabase.get_user(token)
    if user is not None:
        with _verified_lock:
            if len(_verified) > 1000:
                _verified.clear()
            _verified[key] = (now + VERIFIED_TTL_S, user)
    return user


def forget_token(token: str) -> None:
    with _verified_lock:
        _verified.pop(_token_key(token), None)


def forget_user(user_id: str) -> None:
    """Drop a user's cached tokens, after their sessions were revoked."""
    with _verified_lock:
        for key in [k for k, (_, user) in _verified.items() if user.id == user_id]:
            del _verified[key]


def is_secure(request: Request) -> bool:
    if config.COOKIE_SECURE in ("true", "false"):
        return config.COOKIE_SECURE == "true"
    forwarded = request.headers.get("x-forwarded-proto", "").split(",")[0].strip()
    return (forwarded or request.url.scheme) == "https"


def set_session_cookies(response: Response, session: Session, secure: bool) -> None:
    common: dict[str, Any] = {"httponly": True, "samesite": "lax", "secure": secure, "path": "/"}
    response.set_cookie(ACCESS_COOKIE, session.access_token, max_age=session.expires_in, **common)
    response.set_cookie(REFRESH_COOKIE, session.refresh_token, max_age=REFRESH_MAX_AGE_S, **common)


def is_local_request(scope: Scope) -> bool:
    """From this machine and not through a proxy: the only requests `LOCAL_DEV_MODE` lets in.
    (`testclient` is what FastAPI's TestClient reports.)"""
    client = scope.get("client")
    host = client[0] if client else ""
    forwarded = any(name.lower() == b"x-forwarded-for" for name, _ in scope.get("headers", []))
    return host in _LOOPBACK and not forwarded


def set_dev_cookie(response: Response) -> None:
    response.set_cookie(DEV_COOKIE, "1", httponly=True, samesite="lax", path="/")


def clear_session_cookies(response: Response, secure: bool) -> None:
    response.delete_cookie(DEV_COOKIE, path="/", httponly=True, samesite="lax")
    for name in (ACCESS_COOKIE, REFRESH_COOKIE):
        response.delete_cookie(name, path="/", secure=secure, httponly=True, samesite="lax")


_CLEAR = object()
"""`_resolve` result: the refresh token is dead, so drop both cookies."""


def _resolve(access: str | None, refresh: str | None) -> tuple[SupabaseUser | None, Any]:
    """(user, new session | _CLEAR | None) from the request's cookies. Blocking."""
    if access:
        user = user_for_token(access)
        if user is not None:
            return user, None
    if refresh:
        try:
            session = supabase.refresh(refresh)
        except AuthError as exc:
            if exc.status == 401:
                return None, _CLEAR
            raise
        return session.user, session
    return None, None


def _resolve_access(token: str | None, refresh: str | None) -> tuple[SupabaseUser | None, str, Any]:
    """`_resolve`, plus the user's access status ("approved" or a `NOT_APPROVED` key).

    Checked on every request (not cached) so `deny` works at once, and so a token taken
    straight from Supabase with the public anon key can't skip the approval.
    """
    user, change = _resolve(token, refresh)
    status = (access.status_of(user.id, user.email) or "none") if user is not None else ""
    return user, status, change


def _cookie_headers(change: Any, request: Request) -> list[str]:
    """The `set-cookie` headers that carry out `change` (see `_resolve`)."""
    if change is None:
        return []
    holder = Response()
    if change is _CLEAR:
        clear_session_cookies(holder, is_secure(request))
    else:
        set_session_cookies(holder, change, is_secure(request))
    return holder.headers.getlist("set-cookie")


class SessionMiddleware:
    """Pure ASGI, so streamed responses (search events) pass through untouched."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        if (
            scope["type"] != "http"
            or not config.sign_in_required()
            or not path.startswith("/api/")
            or path.startswith("/api/auth/")
        ):
            await self.app(scope, receive, send)
            return
        if config.LOCAL_DEV_MODE:
            signed_in = DEV_COOKIE in Request(scope).cookies and is_local_request(scope)
            scope.setdefault("state", {})[_STATE_KEY] = DEV_USER if signed_in else None
            await self.app(scope, receive, send)
            return

        await self._with_accounts(scope, receive, send)

    async def _with_accounts(self, scope: Scope, receive: Receive, send: Send) -> None:
        request = Request(scope)
        try:
            user, status, change = await anyio.to_thread.run_sync(
                _resolve_access,
                request.cookies.get(ACCESS_COOKIE),
                request.cookies.get(REFRESH_COOKIE),
            )
        except AuthError as exc:  # Supabase is down: say so rather than "signed out"
            response = JSONResponse({"detail": exc.message}, exc.status)
            await response(scope, receive, send)
            return
        approved = status == "approved"
        state = scope.setdefault("state", {})
        state[_STATE_KEY] = user if approved else None
        state[_UNAPPROVED_KEY] = None if approved else user
        cookies = _cookie_headers(change, request)

        async def send_with_cookies(message: Message) -> None:
            if message["type"] == "http.response.start" and cookies:
                headers = MutableHeaders(scope=message)
                for cookie in cookies:
                    headers.append("set-cookie", cookie)
            await send(message)

        app = self.app
        if user is not None and not approved and scope.get("path") not in OPEN_TO_UNAPPROVED:
            app = JSONResponse({"detail": NOT_APPROVED[status], "access": status}, 403)
        await app(scope, receive, send_with_cookies)


def _refuse(request: Request) -> NoReturn:
    """401 when signed out, 403 for a signed-in user who isn't approved."""
    if request.scope.get("state", {}).get(_UNAPPROVED_KEY) is not None:
        raise HTTPException(status_code=403, detail=NOT_APPROVED["none"])
    raise HTTPException(status_code=401, detail="Please sign in.")


def current_user(request: Request) -> accounts.User:
    """FastAPI dependency: the signed-in, approved user, or TEST_USER without auth."""
    if not config.sign_in_required():
        return accounts.get_current_user()
    user: SupabaseUser | None = request.scope.get("state", {}).get(_STATE_KEY)
    if user is None:
        _refuse(request)
    if config.LOCAL_DEV_MODE:
        return accounts.get_current_user()
    return accounts.ensure_user(user.id, user.email or user.id)


def is_admin(request: Request) -> bool:
    """True for the owner (`OWNER_EMAIL`). Without accounts (local development, where everyone
    is TEST_USER and the server is open anyway) everyone is, and in `LOCAL_DEV_MODE` the
    signed-in TEST_USER is: the Admin tab can be tried."""
    if not config.sign_in_required():
        return True
    user: SupabaseUser | None = request.scope.get("state", {}).get(_STATE_KEY)
    if config.LOCAL_DEV_MODE:
        return user is not None  # TEST_USER runs the Admin tab locally
    return user is not None and access.is_owner(user.email)


def require_admin(request: Request) -> None:
    """FastAPI dependency for the owner-only `/api/admin` endpoints (401 signed out, else 403)."""
    if config.sign_in_required() and request.scope.get("state", {}).get(_STATE_KEY) is None:
        _refuse(request)
    if not is_admin(request):
        raise HTTPException(status_code=403, detail="Only the owner can open the admin page.")


def account_user(request: Request) -> SupabaseUser:
    """FastAPI dependency for the access endpoints only: any signed-in Supabase account,
    approved or not."""
    if not config.accounts_active():
        raise HTTPException(status_code=404, detail="Accounts are not enabled on this server.")
    state = request.scope.get("state", {})
    user: SupabaseUser | None = state.get(_STATE_KEY) or state.get(_UNAPPROVED_KEY)
    if user is None:
        raise HTTPException(status_code=401, detail="Please sign in.")
    return user


def signed_in_user(request: Request) -> SupabaseUser | None:
    """The approved Supabase account behind this request (None without accounts, in
    `LOCAL_DEV_MODE`, when signed out, or not approved)."""
    if config.LOCAL_DEV_MODE:
        return None
    return request.scope.get("state", {}).get(_STATE_KEY)
