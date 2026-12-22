"""The digest email, as HTML and plain text.

Titles, names and reasons come from scraped pages and an LLM: everything is escaped, and only
http(s) links are used. Styles are inline because mail clients drop stylesheets.
"""

from html import escape
from typing import NamedTuple

import config
from digests.selection import NewJob, NewPerson, Selection

_MUTED = "color:#5f5a52;font-size:14px;margin:2px 0"
_H2 = "font-size:18px;margin:28px 0 4px"
_ITEM = "padding:14px 0;border-bottom:1px solid #e6e0d6"
_NOTE = "background:#f6f2ea;border-radius:8px;padding:10px 12px;font-size:14px;margin:8px 0 0"


class Email(NamedTuple):
    subject: str
    html: str
    text: str


def _count(number: int, one: str, many: str) -> str:
    return f"{number} {one if number == 1 else many}"


def _headline(selection: Selection) -> str:
    parts = []
    if selection.jobs:
        parts.append(_count(len(selection.jobs), "new job", "new jobs"))
    if selection.people:
        parts.append(_count(len(selection.people), "person to meet", "people to meet"))
    return " and ".join(parts)


def _safe_url(url: str) -> str:
    url = url.strip()
    return url if url.lower().startswith(("https://", "http://")) else ""


def _title(label: str, url: str) -> str:
    url = _safe_url(url)
    text = escape(label)
    if url:
        text = f'<a href="{escape(url)}" style="color:#8a4b2a">{text}</a>'
    return f'<div style="font-size:16px;font-weight:700">{text}</div>'


def _meta(*parts: str) -> str:
    return " · ".join(part.strip() for part in parts if part and part.strip())


def _job_parts(item: NewJob) -> tuple[str, str]:
    job = item.job
    score = f"{job.score}/100 fit" if job.score is not None else ""
    meta = _meta(item.company, job.location, job.salary, job.years_required or "", score)
    return meta, job.reason or job.alignment


def _job_html(item: NewJob) -> str:
    meta, why = _job_parts(item)
    return (
        f'<div style="{_ITEM}">{_title(item.job.title, item.job.url)}'
        f'<p style="{_MUTED}">{escape(meta)}</p>'
        f'<p style="margin:6px 0 0;font-size:15px">{escape(why)}</p></div>'
    )


def _person_html(item: NewPerson) -> str:
    person = item.person
    meta = _meta(person.title, item.company, person.shared_background)
    note = ""
    if person.connect_message:
        note = f'<p style="{_NOTE}"><b>Message idea:</b> {escape(person.connect_message)}</p>'
    return (
        f'<div style="{_ITEM}">{_title(person.name, person.profile_url)}'
        f'<p style="{_MUTED}">{escape(meta)}</p>'
        f'<p style="margin:6px 0 0;font-size:15px">{escape(person.alignment)}</p>{note}</div>'
    )


def _text(selection: Selection, name: str, pause_url: str) -> str:
    lines = [f"{_headline(selection)} for {name}", ""]
    if selection.jobs:
        lines += ["JOBS", ""]
        for job in selection.jobs:
            meta, why = _job_parts(job)
            lines += [job.job.title, meta, why, _safe_url(job.job.url), ""]
    if selection.people:
        lines += ["PEOPLE TO CONNECT WITH", ""]
        for item in selection.people:
            person = item.person
            lines += [person.name, _meta(person.title, item.company), person.alignment]
            if person.connect_message:
                lines.append(f"Message idea: {person.connect_message}")
            lines += [_safe_url(person.profile_url), ""]
    if config.APP_BASE_URL:
        lines.append(f"Change this schedule: {config.APP_BASE_URL}/#/digests")
        lines.append(f"Pause these emails: {pause_url}")
    return "\n".join(lines)


def pause_url(token: str) -> str:
    """The pause link, or "" when the server doesn't know its public address."""
    return f"{config.APP_BASE_URL}/unsubscribe/{token}" if config.APP_BASE_URL else ""


def render(selection: Selection, name: str, token: str) -> Email:
    """The email for a non-empty `selection`; `name` is the saved search's name."""
    link = pause_url(token)
    headline = _headline(selection)
    body = [
        f'<h1 style="font-size:22px;margin:0">{escape(headline)}</h1>',
        f'<p style="{_MUTED}">From your saved search “{escape(name)}”</p>',
    ]
    if selection.jobs:
        body.append(f'<h2 style="{_H2}">Jobs</h2>')
        body += [_job_html(job) for job in selection.jobs]
    if selection.people:
        body.append(f'<h2 style="{_H2}">People to connect with</h2>')
        body += [_person_html(person) for person in selection.people]
    if config.APP_BASE_URL:
        app = escape(config.APP_BASE_URL)
        body.append(
            f'<p style="{_MUTED};margin-top:24px">Mark jobs as applied and people as connected '
            f'in <a href="{app}/#/jobs">enishi</a> to keep them out of the next email.<br>'
            f'<a href="{app}/#/digests">Change this schedule</a> · '
            f'<a href="{escape(link)}">Pause these emails</a></p>'
        )
    html = (
        '<!doctype html><html><body style="margin:0;background:#fbf8f2">'
        '<div style="max-width:600px;margin:0 auto;padding:28px 20px;color:#2b2722;'
        'font-family:-apple-system,Segoe UI,Helvetica,Arial,sans-serif;line-height:1.5">'
        f"{''.join(body)}</div></body></html>"
    )
    return Email(f"{headline}: {name}", html, _text(selection, name, link))
