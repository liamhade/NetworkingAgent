"""Who may use the app: emails the owner approved, kept in `<DATABASE_DIR>/access.json`.

A signed-in user who isn't approved can request access, which emails the owner
(`access_requests`). Plan: `docs/sign-in-refactor/plan.md`.

    python -m auth.access list               # pending first
    python -m auth.access approve a@x.com    # also pre-approves an email that hasn't asked
    python -m auth.access deny a@x.com       # blocks it (pending or approved)
    python -m auth.access reset-password a@x.com  # prints a new temporary password

The same actions are on the owner's Admin tab (`admin`). `OWNER_EMAIL` is always approved.
Run from `backend/src`. In the container (`PYTHONPATH` already points at `src`):
`railway ssh -- python -m auth.access approve a@x.com`.
"""

import argparse
import json
import sys
import threading
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

import config

Status = Literal["pending", "approved", "denied"]
_lock = threading.Lock()


class Entry(BaseModel):
    email: str
    status: Status | None = None
    """None: the person has an account but never asked for access."""
    user_id: str = ""
    """Supabase user id, once the person has an account."""
    requested_at: datetime | None = None
    decided_at: datetime | None = None
    google_verified_at: datetime | None = None
    """When Google last confirmed the account holder owns the address."""
    emailed_at: datetime | None = None
    """When the owner was last emailed about this request (see `access_requests`)."""
    link_hash: str = ""
    """SHA-256 of the token in that email's Confirm / Deny links."""
    link_expires_at: datetime | None = None


def normalize(email: str) -> str:
    return email.strip().lower()


def _path() -> Path:
    return Path(config.DATABASE_DIR) / "access.json"


def _load() -> dict[str, Entry]:
    path = _path()
    if not path.is_file():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {email: Entry.model_validate(data) for email, data in raw.items()}


def _save(entries: dict[str, Entry]) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    data = {email: entry.model_dump(mode="json") for email, entry in entries.items()}
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(path)


def now() -> datetime:
    return datetime.now(UTC)


@contextmanager
def editing(save: bool = True) -> Generator[dict[str, Entry]]:
    """The entries by email, locked; written back afterwards if they changed."""
    with _lock:
        entries = _load()
        before = {email: entry.model_copy() for email, entry in entries.items()}
        yield entries
        if save and entries != before:
            _save(entries)


def is_owner(email: str) -> bool:
    """True for `OWNER_EMAIL`, who is always let in and can't be denied."""
    return bool(config.OWNER_EMAIL) and normalize(email) == config.OWNER_EMAIL


def get(email: str) -> Entry | None:
    with _lock:
        return _load().get(normalize(email))


def _link_account(entry: Entry, user_id: str) -> None:
    if entry.user_id and entry.user_id != user_id:
        entry.google_verified_at = None  # a different account: nothing proven about it
    entry.user_id = user_id


def attach_account(email: str, user_id: str) -> None:
    """Remember the account of an email already on the list. Records no request."""
    with editing() as entries:
        entry = entries.get(normalize(email))
        if entry is not None:
            _link_account(entry, user_id)


def record_google_verification(email: str, user_id: str) -> None:
    key = normalize(email)
    with editing() as entries:
        entry = entries.setdefault(key, Entry(email=key))
        _link_account(entry, user_id)
        entry.google_verified_at = now()


def request(email: str, user_id: str) -> Entry:
    """Record that a signed-in user asked for access. Approved and denied stay as they are."""
    key = normalize(email)
    with editing() as entries:
        entry = entries.setdefault(key, Entry(email=key))
        _link_account(entry, user_id)
        if is_owner(key):
            entry.status = "approved"
        elif entry.status is None:
            entry.status = "pending"
            entry.requested_at = now()
        return entry.model_copy()


def apply_decision(entry: Entry, status: Status) -> None:
    """Approve or deny. Any link already emailed stops working."""
    entry.status = status
    entry.decided_at = now()
    entry.link_hash = ""
    entry.link_expires_at = None


def _decide(email: str, status: Status) -> Entry:
    key = normalize(email)
    with editing() as entries:
        entry = entries.setdefault(key, Entry(email=key))
        apply_decision(entry, status)
        return entry.model_copy()


def approve(email: str) -> Entry:
    return _decide(email, "approved")


def deny(email: str) -> Entry:
    """Block an email. Raises `ValueError` for the owner, who can't be locked out."""
    if is_owner(email):
        raise ValueError("The owner's email can't be removed from the whitelist.")
    return _decide(email, "denied")


def list_all() -> list[Entry]:
    order = {"pending": 0, "approved": 1, "denied": 2, None: 3}
    with _lock:
        entries = _load().values()
    oldest = datetime.min.replace(tzinfo=UTC)
    return sorted(entries, key=lambda e: (order[e.status], e.requested_at or oldest, e.email))


def _legacy_invite_user_ids() -> set[str]:
    """Supabase ids that signed up with an invite code, before access requests existed."""
    path = Path(config.DATABASE_DIR) / "invite_codes.json"
    if not path.is_file():
        return set()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return {uid for invite in raw.values() for uid in invite.get("used_by", [])}
    except (ValueError, AttributeError):
        return set()


def status_of(user_id: str, email: str) -> Status | None:
    """The access status of a signed-in Supabase user (None: never requested access)."""
    key = normalize(email)
    if is_owner(key):
        return "approved"
    with _lock:
        entries = _load()
        entry = entries.get(key)
        if entry is not None and entry.status is not None:
            return entry.status
        if user_id and user_id in _legacy_invite_user_ids():
            entries[key] = Entry(email=key, status="approved", user_id=user_id, decided_at=now())
            _save(entries)
            return "approved"
    return None


def _print_requests() -> None:
    entries = list_all()
    if not entries:
        print("No access requests yet.")
    for e in entries:
        when = e.requested_at.strftime("%Y-%m-%d %H:%M") if e.requested_at else "not requested"
        verified = "  google-verified" if e.google_verified_at else ""
        print(f"{e.status or '-':8}  {e.email:40}  {when}{verified}")


def _reset_password(email: str) -> int:
    from . import passwords, supabase

    if not config.auth_enabled():
        print("Accounts are off (no Supabase settings): there's no password.", file=sys.stderr)
        return 1
    try:
        password = passwords.reset(email)
    except supabase.AuthError as exc:
        print(exc.message, file=sys.stderr)
        return 1
    print(f"{normalize(email)}: new temporary password: {password}")
    print("Sign in with it, then change it from the top bar (Change password).")
    return 0


def _apply_command(command: str, email: str) -> int:
    """`approve` or `deny` one email."""
    try:
        entry = approve(email) if command == "approve" else deny(email)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    signed_up = "" if entry.user_id else " (no account yet: they get in as soon as they sign up)"
    print(f"{entry.email}: {entry.status}{signed_up}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m auth.access")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="show every request, pending first")
    for name, text in (
        ("approve", "let this email in"),
        ("deny", "block this email"),
        ("reset-password", "give this account a new temporary password (also the owner's)"),
    ):
        sub.add_parser(name, help=text).add_argument("email")
    args = parser.parse_args(argv)

    if args.command == "list":
        _print_requests()
        return 0
    if "@" not in args.email:
        print(f"Not an email address: {args.email}", file=sys.stderr)
        return 1
    if args.command == "reset-password":
        return _reset_password(args.email)
    return _apply_command(args.command, args.email)


if __name__ == "__main__":
    sys.exit(main())
