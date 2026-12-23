"""The digests API, and the pause link in every email."""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel

import config
import mailer
from auth import session
from digests import runner, store
from digests.models import Digest, LastRun, Run, Schedule, check_minimum
from digests.schedule import first_run, next_run
from userdata import accounts, search_configs

router = APIRouter()
CurrentUser = Annotated[accounts.User, Depends(session.current_user)]


class DigestView(BaseModel):
    """A digest as the page sees it (no pause token, no list of sent keys)."""

    id: str
    config_id: str
    config_name: str | None
    """None: the saved search was deleted."""
    schedule: Schedule
    enabled: bool
    running: bool
    next_run_at: datetime
    last_run: LastRun | None


class DigestList(BaseModel):
    available: bool
    reason: str = ""
    """Why emails can't be sent, when `available` is false."""
    email: str = ""
    """Where the digests go."""
    min_hours: int
    digests: list[DigestView]


class NewDigest(BaseModel):
    config_id: str
    schedule: Schedule


class DigestUpdate(BaseModel):
    config_id: str | None = None
    schedule: Schedule | None = None
    enabled: bool | None = None


def _view(user_id: str, digest: Digest) -> DigestView:
    saved = search_configs.get_config(user_id, digest.config_id)
    return DigestView(
        **digest.model_dump(exclude={"run", "token", "sent", "anchor", "created_at"}),
        config_name=saved.name if saved else None,
        running=digest.run is not None,
    )


def _unavailable(user: accounts.User) -> str:
    if not mailer.configured():
        return "Email isn't set up on this server yet."
    if not runner.recipient(user):
        return "There is no email address to send to."
    return ""


def _require_available(user: accounts.User) -> None:
    if reason := _unavailable(user):
        raise HTTPException(status_code=409, detail=reason)


def _check_config(user_id: str, config_id: str) -> None:
    saved = search_configs.get_config(user_id, config_id)
    if saved is None:
        raise HTTPException(status_code=404, detail="Saved search not found.")
    if not saved.params.background.strip() or not saved.params.looking_for.strip():
        raise HTTPException(
            status_code=422,
            detail="That saved search needs a background and what you're looking for.",
        )


def _check_schedule(schedule: Schedule) -> None:
    try:
        check_minimum(schedule)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _or_404(user_id: str, digest: Digest | None) -> DigestView:
    if digest is None:
        raise HTTPException(status_code=404, detail="Email digest not found.")
    return _view(user_id, digest)


@router.get("/api/digests")
def list_digests(user: CurrentUser) -> DigestList:
    reason = _unavailable(user)
    return DigestList(
        available=not reason,
        reason=reason,
        email=runner.recipient(user),
        min_hours=config.DIGEST_MIN_HOURS,
        digests=[_view(user.id, digest) for digest in store.list_digests(user.id)],
    )


@router.post("/api/digests", status_code=201)
def create_digest(body: NewDigest, user: CurrentUser) -> DigestView:
    _require_available(user)
    _check_config(user.id, body.config_id)
    _check_schedule(body.schedule)
    try:
        digest = store.create(user.id, body.config_id, body.schedule, datetime.now(UTC))
    except store.TooManyDigests as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return _view(user.id, digest)


@router.patch("/api/digests/{digest_id}")
def update_digest(digest_id: str, body: DigestUpdate, user: CurrentUser) -> DigestView:
    """Change the saved search or schedule, or pause (`enabled: false`) and resume."""
    if body.config_id is not None:
        _check_config(user.id, body.config_id)
    if body.schedule is not None:
        _check_schedule(body.schedule)
    if body.enabled:
        _require_available(user)
    now = datetime.now(UTC)

    def change(digest: Digest) -> Digest:
        if body.config_id is not None:
            digest = digest.model_copy(update={"config_id": body.config_id})
        if body.schedule is not None and body.schedule != digest.schedule:
            anchor, first = first_run(body.schedule, now)
            digest = digest.model_copy(
                update={"schedule": body.schedule, "anchor": anchor, "next_run_at": first}
            )
        if body.enabled is False:
            digest = store.pause(digest)
        elif body.enabled and not digest.enabled:
            upcoming = next_run(digest.schedule, digest.anchor, now)
            digest = digest.model_copy(update={"enabled": True, "next_run_at": upcoming})
        return digest

    return _or_404(user.id, store.update(user.id, digest_id, change))


@router.delete("/api/digests/{digest_id}", status_code=204)
def delete_digest(digest_id: str, user: CurrentUser) -> Response:
    if not store.delete(user.id, digest_id):
        raise HTTPException(status_code=404, detail="Email digest not found.")
    return Response(status_code=204)


@router.post("/api/digests/{digest_id}/run", status_code=202)
def run_digest(digest_id: str, user: CurrentUser) -> DigestView:
    """Send now, without changing the schedule (works for a paused digest too)."""
    _require_available(user)

    def change(digest: Digest) -> Digest:
        if digest.run is not None:
            raise HTTPException(status_code=409, detail="This digest is already running.")
        return digest.model_copy(update={"run": Run(started_at=datetime.now(UTC))})

    return _or_404(user.id, store.update(user.id, digest_id, change))


_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="no-referrer"><title>Email digests</title></head>
<body style="font:16px/1.5 system-ui,sans-serif;max-width:440px;margin:15vh auto;padding:0 20px">
{body}</body></html>"""


def _page(body: str, status_code: int = 200) -> HTMLResponse:
    return HTMLResponse(_PAGE.format(body=body), status_code=status_code)


def _unknown_link() -> HTMLResponse:
    return _page("<h1>Link not found</h1><p>This digest was probably deleted already.</p>", 404)


# Outside `/api`, so it works without signing in: the token is the permission.
@router.get("/unsubscribe/{token}")
def confirm_pause(token: str) -> HTMLResponse:
    """Only asks: mail scanners open every link, so a GET must not change anything."""
    if store.find_by_token(token) is None:
        return _unknown_link()
    return _page(
        "<h1>Pause these emails?</h1><p>You can turn them back on from the Digests page.</p>"
        '<form method="post"><button style="font:inherit;padding:10px 18px">Pause emails'
        "</button></form>"
    )


@router.post("/unsubscribe/{token}")
def pause(token: str) -> HTMLResponse:
    """The button above, and one-click unsubscribe from mail clients."""
    found = store.find_by_token(token)
    if found is None:
        return _unknown_link()
    user_id, digest = found
    store.update(user_id, digest.id, store.pause)
    return _page("<h1>Paused</h1><p>You won't get this digest until you resume it.</p>")
