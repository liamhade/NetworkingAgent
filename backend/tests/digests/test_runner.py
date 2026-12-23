"""From a due digest to one email: searches and Resend are fakes, storage is real."""

from datetime import UTC, datetime, timedelta

import pytest

import config
import mailer
import search_runs
from auth import access
from digests import runner, store
from digests.models import Schedule
from schemas import CompanyResult, JobResult, PersonResult, SearchResults, StatusUpdate
from userdata import accounts, history, search_configs, statuses
from userdata.search_params import SearchParams

USER = "TEST_USER"
START = datetime(2026, 12, 22, 20, 0, tzinfo=UTC)
DUE = START + timedelta(days=1)
DAILY = Schedule(unit="day", time="08:00", timezone="America/New_York")


def job(number: int, title: str = "Data analyst") -> JobResult:
    return JobResult(
        title=title,
        url=f"https://jobs.example.com/{number}",
        location="NYC",
        salary="",
        alignment="Fits.",
        rank=number,
    )


def results(*jobs: JobResult, people: tuple[str, ...] = ()) -> SearchResults:
    return SearchResults(
        summary="",
        companies=[
            CompanyResult(
                name="Acme",
                url="",
                description="",
                alignment="",
                jobs=list(jobs),
                people=[
                    PersonResult(
                        name=name,
                        title="Engineer",
                        profile_url=f"https://linkedin.com/in/{name}",
                        alignment="Same school.",
                        connect_message="Hi there",
                    )
                    for name in people
                ],
            )
        ],
    )


class World:
    """Fakes for the search runner and the mailer, recording what was asked."""

    def __init__(self) -> None:
        self.searches: list[str] = []
        self.emails: list[dict] = []
        self.mail_errors: list[mailer.MailError] = []
        self.full = False

    def start(self, user_id, request, search_id) -> None:
        if self.full:
            raise search_runs.TooManySearches("full")
        history.start_search(user_id, request, search_id)
        self.searches.append(search_id)

    def send(self, **email) -> None:
        if self.mail_errors:
            raise self.mail_errors.pop(0)
        self.emails.append(email)

    def finish(self, found: SearchResults) -> None:
        history.finish_search(USER, self.searches[-1], found, None)


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> World:
    fake = World()
    monkeypatch.setattr(search_runs, "start", fake.start)
    monkeypatch.setattr(mailer, "send", fake.send)
    monkeypatch.setattr(config, "RESEND_API_KEY", "re_test")
    monkeypatch.setattr(config, "DIGEST_FROM_EMAIL", "digest@example.com")
    monkeypatch.setattr(config, "OWNER_EMAIL", "me@example.com")
    monkeypatch.setattr(config, "APP_BASE_URL", "https://app.example.com")
    accounts.seed()
    return fake


def make_digest() -> str:
    params = SearchParams(background="Analyst", looking_for="Data roles")
    saved = search_configs.create(USER, params, "NYC data")
    return store.create(USER, saved.id, DAILY, START).id


def current():
    return store.list_digests(USER)[0]


def test_nothing_happens_before_the_time(world: World) -> None:
    make_digest()
    runner.tick(START + timedelta(hours=1))
    assert world.searches == []


def test_a_due_digest_searches_once_then_emails_once(world: World) -> None:
    make_digest()
    runner.tick(DUE)
    runner.tick(DUE + timedelta(seconds=30))  # Still searching.
    assert len(world.searches) == 1
    assert current().next_run_at == datetime(2026, 12, 24, 13, 0, tzinfo=UTC)

    world.finish(results(job(2, "Second"), job(1, "First"), people=("ada",)))
    runner.tick(DUE + timedelta(minutes=2))
    runner.tick(DUE + timedelta(minutes=3))
    [email] = world.emails
    assert email["to"] == "me@example.com"
    assert email["subject"] == "2 new jobs and 1 person to meet: NYC data"
    assert email["text"].index("First") < email["text"].index("Second")
    assert "Hi there" in email["html"]
    assert email["key"] == f"digest-{world.searches[0]}"
    assert email["headers"]["List-Unsubscribe"].startswith("<https://app.example.com/unsubscribe/")
    last = current().last_run
    assert last is not None and (last.status, last.jobs, last.people) == ("sent", 2, 1)


def test_later_emails_only_have_what_is_new(world: World) -> None:
    make_digest()
    runner.tick(DUE)
    world.finish(results(job(1), people=("ada",)))
    runner.tick(DUE)

    runner.tick(DUE + timedelta(days=1))
    world.finish(results(job(1), job(2, "Fresh"), job(3, "Applied"), people=("ada",)))
    statuses.set_status(
        USER, StatusUpdate(kind="job", key="job:url:jobs.example.com/3", active=True)
    )
    runner.tick(DUE + timedelta(days=1))
    assert world.emails[1]["subject"] == "1 new job: NYC data"
    assert "Fresh" in world.emails[1]["text"]

    runner.tick(DUE + timedelta(days=2))
    world.finish(results(job(1), job(2)))
    runner.tick(DUE + timedelta(days=2))
    assert len(world.emails) == 2
    assert current().last_run.status == "nothing_new"


def test_missed_days_are_sent_once(world: World) -> None:
    make_digest()
    runner.tick(DUE + timedelta(days=10))
    world.finish(results(job(1)))
    runner.tick(DUE + timedelta(days=10, minutes=1))
    runner.tick(DUE + timedelta(days=10, minutes=2))
    assert (len(world.searches), len(world.emails)) == (1, 1)


def test_a_search_cut_off_by_a_restart_is_retried(world: World) -> None:
    make_digest()
    runner.tick(DUE)
    history.mark_interrupted()  # What the server does when it starts.
    runner.tick(DUE + timedelta(minutes=1))
    assert len(world.searches) == 1  # Not straight away.
    runner.tick(DUE + timedelta(minutes=7))
    assert len(world.searches) == 2
    world.finish(results(job(1)))
    runner.tick(DUE + timedelta(minutes=9))
    assert len(world.emails) == 1


def test_a_search_that_keeps_failing_gives_up(world: World) -> None:
    make_digest()
    for minute in range(0, 60, 6):
        runner.tick(DUE + timedelta(minutes=minute))
        history.fail_search(USER, world.searches[-1], "No boards answered.")
    assert len(world.searches) == runner.MAX_SEARCH_ATTEMPTS
    last = current().last_run
    assert (last.status, last.detail) == ("failed", "No boards answered.")


def test_a_full_server_makes_the_digest_wait(world: World) -> None:
    make_digest()
    world.full = True
    runner.tick(DUE)
    assert world.searches == [] and current().run is not None
    world.full = False
    runner.tick(DUE + timedelta(seconds=30))
    assert len(world.searches) == 1


def test_only_one_digest_searches_at_a_time(world: World) -> None:
    make_digest()
    make_digest()
    runner.tick(DUE)
    runner.tick(DUE + timedelta(seconds=30))
    assert len(world.searches) == 1
    world.finish(results(job(1)))
    runner.tick(DUE + timedelta(seconds=60))
    assert len(world.searches) == 2


def test_email_is_retried_with_the_same_key_and_not_marked_sent_early(world: World) -> None:
    make_digest()
    runner.tick(DUE)
    world.finish(results(job(1)))
    world.mail_errors = [mailer.MailError("Down", retry=True)]
    runner.tick(DUE + timedelta(minutes=1))
    assert current().sent == [] and world.emails == []
    runner.tick(DUE + timedelta(minutes=2))  # Too soon.
    assert world.emails == []
    runner.tick(DUE + timedelta(minutes=7))
    assert len(world.emails) == 1 and len(world.searches) == 1


def test_a_refused_email_is_reported(world: World) -> None:
    make_digest()
    runner.tick(DUE)
    world.finish(results(job(1)))
    world.mail_errors = [mailer.MailError("Domain not verified", retry=False)]
    runner.tick(DUE)
    assert current().run is None
    assert current().last_run.detail == "Domain not verified"
    assert current().sent == []  # They go in the next email instead.


def test_pausing_during_the_search_stops_the_email(world: World) -> None:
    digest_id = make_digest()
    runner.tick(DUE)
    store.update(USER, digest_id, store.pause)
    world.finish(results(job(1)))
    runner.tick(DUE + timedelta(minutes=1))
    runner.tick(DUE + timedelta(days=5))
    assert world.emails == [] and len(world.searches) == 1


def test_deleting_the_saved_search_pauses_the_digest(world: World) -> None:
    make_digest()
    search_configs.delete(USER, current().config_id)
    runner.tick(DUE)
    assert not current().enabled
    assert "saved search was deleted" in current().last_run.detail


def test_someone_removed_from_the_whitelist_gets_nothing(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_digest()
    monkeypatch.setattr(config, "accounts_active", lambda: True)
    user = accounts.ensure_user("u1", "ann@example.com")
    assert runner.recipient(user) == "ann@example.com"
    access.approve("ann@example.com")
    assert runner.may_run(user)
    access.deny("ann@example.com")
    assert not runner.may_run(user)
    runner.tick(DUE)  # TEST_USER was never approved either.
    assert world.searches == [] and not current().enabled


def test_scraped_text_cannot_inject_html_or_links(world: World) -> None:
    make_digest()
    runner.tick(DUE)
    bad = job(1, "<script>alert(1)</script>").model_copy(update={"url": "javascript:alert(1)"})
    world.finish(results(bad))
    runner.tick(DUE)
    assert "<script>" not in world.emails[0]["html"]
    assert "javascript:" not in world.emails[0]["html"]
