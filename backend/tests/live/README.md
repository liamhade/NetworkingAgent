# Live runs

Real searches from this checkout, to read by hand: no server, no deployed app, nothing saved to
`database/`. They cost money and use the network, so `pytest` never runs them.

Setup: `ANTHROPIC_KEY` in `.env` at the repo root (`.env.example` lists the optional keys).
From `backend/`:

```powershell
.\.venv\Scripts\python.exe tests\live\run_search.py --scenario biotech
.\.venv\Scripts\python.exe tests\live\run_search.py --goal "Product manager roles in health tech"
.\.venv\Scripts\python.exe tests\live\run_search.py --background-file me.txt --jobs-only
```

Each run writes a Markdown report and the raw data (`.json`) to `tests/live/out/`, which is
gitignored. The report has the plan, the ranked jobs with links and an empty "Good?" column to
fill in, the jobs that were found but dropped (and by which step), the people, and every step.

- `--scenario all` runs every goal in `scenarios.py`.
- `--jobs-only` stops after the ranking, before the people search.

## Compare two versions

```powershell
git worktree add ..\..\agent-main origin/main
.\.venv\Scripts\python.exe tests\live\run_search.py --scenario all --jobs-only --compare ..\..\agent-main\backend\src
.\.venv\Scripts\python.exe tests\live\rank_test_jobs.py --before ..\..\agent-main\backend\src
```

- `run_search.py --compare` searches the real boards with both, so the jobs can differ a little.
- `rank_test_jobs.py` gives both the same made-up jobs, so only the plan and ranking differ, and
  it can count how many wanted, background-only and too-senior jobs came back.
