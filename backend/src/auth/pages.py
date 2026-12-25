"""HTML for the access request email and the pages its links open.

The address shown was typed by the requester, so everything is escaped.
"""

from html import escape
from typing import NamedTuple

from fastapi.responses import HTMLResponse

VERIFIED = "Google has verified that they own this address."
UNVERIFIED = (
    "UNVERIFIED: they signed up with a password, so anyone could have typed this address. "
    "Confirm only if you know it is really them."
)


class Email(NamedTuple):
    subject: str
    html: str
    text: str


def request_email(
    email: str, verified: bool, *, confirm_url: str, deny_url: str, days: int
) -> Email:
    note = VERIFIED if verified else UNVERIFIED
    button = "display:inline-block;padding:10px 18px;border-radius:8px;text-decoration:none"
    html = (
        '<div style="font:16px/1.5 system-ui,sans-serif;color:#2b2420">'
        f"<p><strong>{escape(email)}</strong> asks for access to Enishi.</p>"
        f"<p>{escape(note)}</p>"
        f'<p><a href="{escape(confirm_url)}" style="{button};background:#c2410c;color:#fff">'
        "Confirm</a>&nbsp; "
        f'<a href="{escape(deny_url)}" style="{button};border:1px solid #8f7b63;color:#2b2420">'
        "Deny</a></p>"
        f'<p style="color:#6b5e54;font-size:14px">The links work once, for {days} days. '
        "You can also decide on the Admin tab.</p></div>"
    )
    text = (
        f"{email} asks for access to Enishi.\n{note}\n\n"
        f"Confirm: {confirm_url}\nDeny: {deny_url}\n\n"
        f"The links work once, for {days} days. You can also decide on the Admin tab."
    )
    return Email(f"Enishi access request from {email}", html, text)


_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Enishi access request</title><style>
:root{{color-scheme:light dark;--bg:#faf6f0;--text:#2b2420;--accent:#c2410c;--on:#fff}}
@media (prefers-color-scheme:dark){{
:root{{--bg:#0a0a0b;--text:#f2f4f7;--accent:#7dc4ff;--on:#04121f}}}}
body{{font:16px/1.5 system-ui,sans-serif;background:var(--bg);color:var(--text);
max-width:440px;margin:15vh auto;padding:0 20px;overflow-wrap:anywhere}}
button{{font:inherit;font-weight:600;padding:10px 18px;border:0;border-radius:10px;
background:var(--accent);color:var(--on);cursor:pointer}}
</style></head><body>{body}</body></html>"""

_HEADERS = {
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; "
    "form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
}


def _page(body: str, status_code: int = 200) -> HTMLResponse:
    return HTMLResponse(_PAGE.format(body=body), status_code=status_code, headers=_HEADERS)


def ask(email: str, verified: bool, token: str, action: str) -> HTMLResponse:
    """The page a link opens. It changes nothing: mail scanners open every link."""
    heading, label = (
        ("Give access?", "Confirm access") if action == "confirm" else ("Deny access?", "Deny")
    )
    return _page(
        f"<h1>{heading}</h1><p><strong>{escape(email)}</strong> asks for access to Enishi.</p>"
        f"<p>{escape(VERIFIED if verified else UNVERIFIED)}</p>"
        '<form method="post" action="decision">'
        f'<input type="hidden" name="token" value="{escape(token)}">'
        f'<input type="hidden" name="action" value="{escape(action)}">'
        f'<button type="submit">{label}</button></form>'
    )


def decided(email: str, approved: bool) -> HTMLResponse:
    who = f"<strong>{escape(email)}</strong>"
    if approved:
        return _page(f"<h1>Access given</h1><p>{who} can now use Enishi.</p>")
    return _page(f"<h1>Request denied</h1><p>{who} stays off the whitelist.</p>")


def dead_link() -> HTMLResponse:
    return _page(
        "<h1>This link no longer works</h1><p>It was already used, has expired, or a newer "
        "request or decision replaced it. Nothing was changed. You can decide on the Admin "
        "tab.</p>",
        404,
    )
