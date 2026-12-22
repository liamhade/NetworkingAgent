"""Send one email through Resend's HTTPS API (Railway blocks SMTP below its Pro plan)."""

import logging

import requests

import config

log = logging.getLogger(__name__)

API_URL = "https://api.resend.com/emails"
TIMEOUT_S = 20


class MailError(RuntimeError):
    """The email was not accepted. `retry`: trying again later may work."""

    def __init__(self, message: str, retry: bool) -> None:
        super().__init__(message)
        self.retry = retry


def configured() -> bool:
    return bool(config.RESEND_API_KEY and config.DIGEST_FROM_EMAIL)


def send(
    *, to: str, subject: str, html: str, text: str, key: str, headers: dict[str, str] | None = None
) -> None:
    """Send an email. `key` makes it safe to repeat: Resend sends one email per key (24 h)."""
    try:
        response = requests.post(
            API_URL,
            headers={
                "Authorization": f"Bearer {config.RESEND_API_KEY}",
                "Idempotency-Key": key,
                "User-Agent": "networking-agent",
            },
            json={
                "from": config.DIGEST_FROM_EMAIL,
                "to": [to],
                "subject": " ".join(subject.split()),
                "html": html,
                "text": text,
                "headers": headers or {},
            },
            timeout=TIMEOUT_S,
        )
    except requests.RequestException as exc:
        raise MailError("Could not reach the email service.", retry=True) from exc
    if response.ok:
        return
    try:
        body = response.json()
        name, message = str(body.get("name", "")), str(body.get("message", ""))
    except (ValueError, AttributeError):
        name, message = "", ""
    if name == "invalid_idempotent_request":
        return  # This key was already sent (with slightly different content): done.
    log.warning("Resend refused an email: %s %s %s", response.status_code, name, message)
    retry = response.status_code in (409, 429) or response.status_code >= 500
    raise MailError(
        f"The email service refused the email ({message or response.status_code}).", retry
    )
