"""Sign-up, sign-in (password or Google), sign-out, passwords, access requests and the emailed
decision links."""

import logging
import re
import secrets
from datetime import datetime
from typing import Annotated, Any, Literal, TypeVar

from fastapi import APIRouter, Body, Depends, Form, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, Field, ValidationError
from requests import RequestException

import config
from userdata import accounts

from . import access, access_requests, google, pages, passwords, session, supabase

log = logging.getLogger(__name__)
router = APIRouter()

_SECRET_QUERY = re.compile(r"\b(token|code|state)=[^&\s]+")


class RedactSecrets(logging.Filter):
    """Keep link tokens and OAuth codes out of uvicorn's access log, which prints queries."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(
                _SECRET_QUERY.sub(r"\1=[redacted]", arg) if isinstance(arg, str) else arg
                for arg in record.args
            )
        return True


logging.getLogger("uvicorn.access").addFilter(RedactSecrets())


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(min_length=1, max_length=128)


class SignupRequest(LoginRequest):
    password: str = Field(min_length=8, max_length=128)


class AuthConfig(BaseModel):
    enabled: bool
    """False in development: everyone is TEST_USER and there is nothing to sign in to."""
    local_dev: bool = False
    """`LOCAL_DEV_MODE`: any credentials sign in as TEST_USER."""
    google_url: str = ""
    """Where "Continue with Google" goes; empty when it isn't set up. On `APP_BASE_URL`, so the
    state cookie is set on the host Google returns to."""


@router.get("/api/auth/config")
def auth_config() -> AuthConfig:
    if config.LOCAL_DEV_MODE:
        return AuthConfig(enabled=True, local_dev=True)
    url = f"{config.APP_BASE_URL}{GOOGLE_START}" if google.configured() else ""
    return AuthConfig(enabled=config.auth_enabled(), google_url=url)


def require_accounts() -> None:
    """404 unless real Supabase accounts are in use (not without them, not in LOCAL_DEV_MODE)."""
    if config.LOCAL_DEV_MODE:
        raise HTTPException(status_code=404, detail="There are no passwords in local dev mode.")
    if not config.auth_enabled():
        raise HTTPException(status_code=404, detail="Accounts are not enabled on this server.")


def _dev_sign_in(request: Request) -> JSONResponse:
    """`LOCAL_DEV_MODE`: sign in as TEST_USER whatever was typed (loopback requests only)."""
    if not session.is_local_request(request.scope):
        raise HTTPException(
            status_code=403, detail="Local dev mode only signs in from this machine (localhost)."
        )
    response = JSONResponse(accounts.get_current_user().model_dump(mode="json"))
    session.set_dev_cookie(response)
    return response


AuthBody = Annotated[dict[str, Any] | None, Body()]
"""Sign-in bodies are checked inside the endpoint, so LOCAL_DEV_MODE can take anything."""


_Model = TypeVar("_Model", bound=BaseModel)


def _parse(model: type[_Model], body: dict[str, Any] | None) -> _Model:
    try:
        return model.model_validate(body or {})
    except ValidationError as exc:
        raise RequestValidationError(exc.errors(include_url=False)) from exc


def _account_record(user: supabase.SupabaseUser) -> tuple[str, accounts.User | None]:
    """The access status, and the app's user record (made only for approved accounts)."""
    status = access.status_of(user.id, user.email) or "none"
    if status != "approved":
        return status, None
    return status, accounts.ensure_user(user.id, user.email or user.id)


def _signed_in(request: Request, new_session: supabase.Session) -> JSONResponse:
    """Set the session cookies, approved or not: the body says which. An unapproved account
    can then only ask for access (`session.SessionMiddleware`)."""
    status, record = _account_record(new_session.user)
    response = JSONResponse(record.model_dump(mode="json") if record else {"access": status})
    session.set_session_cookies(response, new_session, session.is_secure(request))
    return response


@router.post("/api/auth/login")
def login(request: Request, raw: AuthBody = None) -> JSONResponse:
    """Sign in with email + password; sets the session cookies."""
    if config.LOCAL_DEV_MODE:
        return _dev_sign_in(request)
    require_accounts()
    body = _parse(LoginRequest, raw)
    return _signed_in(request, supabase.password_login(body.email.strip(), body.password))


@router.post("/api/auth/signup")
def signup(request: Request, raw: AuthBody = None) -> JSONResponse:
    """Create an account and sign in. This is not an access request.

    In LOCAL_DEV_MODE: signs in as TEST_USER, like `login`.
    """
    if config.LOCAL_DEV_MODE:
        return _dev_sign_in(request)
    require_accounts()
    body = _parse(SignupRequest, raw)
    email = access.normalize(body.email)
    created = supabase.admin_create_user(email, body.password)
    access.attach_account(email, created.id)
    log.info("Created account %s", created.id)
    return _signed_in(request, supabase.password_login(email, body.password))


@router.post("/api/auth/logout", status_code=204)
def logout(request: Request) -> Response:
    """Sign out: revoke the session at Supabase and drop the cookies."""
    token = request.cookies.get(session.ACCESS_COOKIE)
    if token and config.accounts_active():
        session.forget_token(token)
        supabase.logout(token)
    response = Response(status_code=204)
    session.clear_session_cookies(response, session.is_secure(request))
    return response


GOOGLE_START = "/api/auth/google/start"
FLOW_COOKIE = "na_google"
FLOW_MAX_AGE_S = 600
FLOW_PATH = "/api/auth/google"


@router.get(GOOGLE_START)
def google_start(request: Request) -> RedirectResponse:
    if not google.configured():
        raise HTTPException(status_code=404, detail="Google sign-in isn't set up on this server.")
    flow = google.new_flow()
    response = RedirectResponse(google.authorization_url(flow), status_code=303)
    response.set_cookie(
        FLOW_COOKIE,
        ".".join(flow),
        max_age=FLOW_MAX_AGE_S,
        path=FLOW_PATH,
        httponly=True,
        samesite="lax",
        secure=session.is_secure(request),
    )
    return response


def _flow_from_cookie(request: Request, state: str) -> google.Flow:
    """The attempt this browser started, if `state` is the one it was given."""
    parts = request.cookies.get(FLOW_COOKIE, "").split(".")
    if len(parts) != 3 or not secrets.compare_digest(parts[0].encode(), state.encode()):
        raise google.GoogleError("expired", "state mismatch")
    return google.Flow(*parts)


def _google_session(request: Request, code: str, state: str, error: str) -> supabase.Session:
    flow = _flow_from_cookie(request, state)
    if error or not code:
        raise google.GoogleError("cancelled" if error == "access_denied" else "failed")
    return google.sign_in(google.verified_email(code, flow))


@router.get(google.CALLBACK_PATH)
def google_callback(
    request: Request, code: str = "", state: str = "", error: str = ""
) -> RedirectResponse:
    """Where Google sends the browser back. Only ever redirects to the app's own front page."""
    if not google.configured():
        raise HTTPException(status_code=404, detail="Google sign-in isn't set up on this server.")
    try:
        new_session = _google_session(request, code, state, error)
        _account_record(new_session.user)
        response = RedirectResponse("/", status_code=303)
        session.set_session_cookies(response, new_session, session.is_secure(request))
    except (google.GoogleError, supabase.AuthError, RequestException) as exc:
        reason = exc.code if isinstance(exc, google.GoogleError) else "failed"
        log.warning("Google sign-in did not finish (%s): %s", reason, type(exc).__name__)
        response = RedirectResponse(f"/?signin_error={reason}", status_code=303)
    response.delete_cookie(FLOW_COOKIE, path=FLOW_PATH)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=passwords.MIN_LENGTH, max_length=128)


@router.post("/api/account/password", status_code=204)
def change_password(body: ChangePasswordRequest, request: Request) -> Response:
    """The signed-in user changes their own password (needs the current one)."""
    require_accounts()
    user = session.signed_in_user(request)
    if user is None:
        raise HTTPException(status_code=401, detail="Please sign in.")
    passwords.change(user.id, user.email, body.current_password, body.new_password)
    log.info("Account %s changed its password", user.id)
    return Response(status_code=204)


class AccessState(BaseModel):
    status: Literal["none", "pending", "approved", "denied"]
    email: str
    emailed: bool = False
    """The owner was emailed about this request."""
    resend_at: datetime | None = None
    """Until then, no further email is sent."""
    problem: str = ""
    """Why the email just asked for didn't go."""


AccountUser = Annotated[supabase.SupabaseUser, Depends(session.account_user)]


def _state(user: supabase.SupabaseUser, problem: str = "") -> AccessState:
    status = access.status_of(user.id, user.email) or "none"
    entry = access.get(user.email)
    state = AccessState(status=status, email=user.email, problem=problem)
    if status == "pending" and entry is not None:
        state.emailed = entry.emailed_at is not None
        state.resend_at = access_requests.resend_at(entry)
    return state


@router.get("/api/access")
def access_state(user: AccountUser) -> AccessState:
    """Where the signed-in account stands (open to unapproved accounts)."""
    return _state(user)


@router.post("/api/access/request")
def request_access(user: AccountUser) -> AccessState:
    """Ask the owner for access, or remind them. A denied account can't ask again."""
    problem = ""
    if access.status_of(user.id, user.email) in (None, "pending"):
        access.request(user.email, user.id)
        log.info("Access request from account %s", user.id)
        problem = access_requests.notify(user.email)
    return _state(user, problem)


# Under /api/auth/ so it needs no sign-in (the token is the permission) and Vite proxies it.
@router.get(access_requests.DECISION_PATH)
def decision_page(token: str = "", action: str = "confirm") -> HTMLResponse:
    """Only asks: mail scanners open every link, so a GET must not change anything."""
    entry = access_requests.find(token)
    if entry is None or action not in ("confirm", "deny"):
        return pages.dead_link()
    return pages.ask(entry.email, entry.google_verified_at is not None, token, action)


@router.post(access_requests.DECISION_PATH)
def decision(
    token: Annotated[str, Form()] = "", action: Annotated[str, Form()] = ""
) -> HTMLResponse:
    entry = None
    if action in ("confirm", "deny"):
        entry = access_requests.decide(token, action)
    if entry is None:
        return pages.dead_link()
    log.info("Access %s by emailed link for account %s", entry.status, entry.user_id)
    return pages.decided(entry.email, entry.status == "approved")
