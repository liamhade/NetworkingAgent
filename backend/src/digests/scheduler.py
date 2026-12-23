"""The thread that runs `runner.tick` while the server is up (one server process only)."""

import logging
import threading
from datetime import UTC, datetime

import mailer
from digests import runner

log = logging.getLogger(__name__)

TICK_SECONDS = 30.0
_stop = threading.Event()
_thread: threading.Thread | None = None


def start() -> None:
    """Start ticking. Does nothing when email isn't configured: no search would be useful."""
    global _thread
    if not mailer.configured():
        log.info("Email digests are off (RESEND_API_KEY and DIGEST_FROM_EMAIL are not set)")
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="digests", daemon=True)
    _thread.start()


def stop() -> None:
    _stop.set()
    if _thread is not None:
        _thread.join(timeout=5)


def _loop() -> None:
    while not _stop.is_set():
        try:
            runner.tick(datetime.now(UTC))
        except Exception:  # noqa: BLE001
            log.exception("Digest tick failed")  # Never let the thread die.
        _stop.wait(TICK_SECONDS)
