"""Scheduled email digests: run a saved search on an interval and email what is new.

- `models`: a digest, its schedule and its run state.
- `schedule`: when a digest runs next.
- `store`: `digests.json` per user.
- `selection`: the new jobs and people in a search's results.
- `render`: the email.
- `runner`: `tick(now)` moves every digest one step forward.
- `scheduler`: the thread that calls `tick`.
- `routes`: the API and the pause link.

Plan: `docs/email-digests/plan.md`.
"""
