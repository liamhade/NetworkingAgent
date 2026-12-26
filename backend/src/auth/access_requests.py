"""Emailing the owner about an access request, and the Confirm / Deny links in that email.

A link carries a random token; only its hash is kept, on the requester's access entry. It
works once, for `LINK_TTL`, and stops working when a newer email is sent or the owner decides
by hand (`access.approve` / `deny`). Plan: `docs/sign-in-refactor/plan.md`.
"""

import hashlib
import hmac
import logging
import secrets
from datetime import datetime, timedelta
from typing import Literal

import config
import mailer

from . import access, pages

log = logging.getLogger(__name__)

LINK_TTL = timedelta(days=7)
COOLDOWN = timedelta(hours=24)
"""One request email per account in this time."""
DAILY_CAP = 20
"""Request emails in 24 h over all accounts: anyone can create an account."""
DECISION_PATH = "/api/auth/decision"
Action = Literal["confirm", "deny"]

NOT_SENT = "Your request is saved, but we couldn't email an administrator. Please try again."
TOO_MANY = (
    "Your request is saved, but too many request emails went out today. Please try again tomorrow."
)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def resend_at(entry: access.Entry) -> datetime | None:
    """When another email may be sent, or None if it may be sent now."""
    if entry.emailed_at is None or entry.emailed_at + COOLDOWN <= access.now():
        return None
    return entry.emailed_at + COOLDOWN


def _reserve(email: str) -> tuple[str, access.Entry, access.Entry] | str:
    """Store a new link before sending, so two clicks can't both send. Returns (token, entry,
    entry as it was), or why nothing should be sent ("" for the cooldown)."""
    with access.editing() as entries:
        entry = entries.get(email)
        if entry is None or entry.status != "pending" or resend_at(entry):
            return ""
        since = access.now() - COOLDOWN
        if sum(1 for e in entries.values() if e.emailed_at and e.emailed_at > since) >= DAILY_CAP:
            return TOO_MANY
        before = entry.model_copy()
        token = secrets.token_urlsafe(32)
        entry.link_hash = _hash(token)
        entry.link_expires_at = access.now() + LINK_TTL
        entry.emailed_at = access.now()
        return token, entry.model_copy(), before


def _release(sent: access.Entry, before: access.Entry) -> None:
    """The send failed: put the previous link back, unless something changed meanwhile."""
    with access.editing() as entries:
        entry = entries.get(sent.email)
        if entry is None or entry.link_hash != sent.link_hash:
            return
        entry.link_hash = before.link_hash
        entry.link_expires_at = before.link_expires_at
        entry.emailed_at = before.emailed_at


def _send(token: str, entry: access.Entry) -> None:
    if not (config.PERMISSION_REQUEST_RECIPIENT and config.APP_BASE_URL and mailer.configured()):
        raise mailer.MailError("Access request email is not set up.", retry=False)
    link = f"{config.APP_BASE_URL}{DECISION_PATH}?token={token}"
    message = pages.request_email(
        entry.email,
        entry.google_verified_at is not None,
        confirm_url=f"{link}&action=confirm",
        deny_url=f"{link}&action=deny",
        days=LINK_TTL.days,
    )
    mailer.send(
        to=config.PERMISSION_REQUEST_RECIPIENT,
        subject=message.subject,
        html=message.html,
        text=message.text,
        key=f"access-{entry.link_hash[:32]}",
    )


def notify(email: str) -> str:
    """Email the owner about `email`'s pending request, unless one just went. Returns what to
    tell the requester if it could not be sent, else ""."""
    reserved = _reserve(access.normalize(email))
    if isinstance(reserved, str):
        return reserved
    token, entry, before = reserved
    try:
        _send(token, entry)
    except mailer.MailError as exc:
        log.warning("Access request email not sent: %s", exc)
        _release(entry, before)
        return NOT_SENT
    return ""


def _match(entries: dict[str, access.Entry], token: str) -> access.Entry | None:
    wanted = _hash(token)
    for entry in entries.values():
        if entry.link_hash and hmac.compare_digest(entry.link_hash, wanted):
            expired = entry.link_expires_at is None or entry.link_expires_at <= access.now()
            return None if expired else entry
    return None


def find(token: str) -> access.Entry | None:
    """The request a link is for, or None if it is unknown, used, replaced or expired."""
    with access.editing(save=False) as entries:
        return _match(entries, token)


def decide(token: str, action: Action) -> access.Entry | None:
    """Carry out a link's decision, once. None: the link no longer works (or it would deny the
    owner), so nothing changed."""
    with access.editing() as entries:
        entry = _match(entries, token)
        if entry is None or (action == "deny" and access.is_owner(entry.email)):
            return None
        access.apply_decision(entry, "approved" if action == "confirm" else "denied")
        return entry.model_copy()
