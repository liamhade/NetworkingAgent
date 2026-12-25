"""Run the real search from this checkout and write a report to read by hand.

Real job boards and real models, but no server, no saved searches and no deployed app. Needs
the same `.env` as the app. Not collected by pytest. See `README.md` here.

    python tests/live/run_search.py --scenario biotech
    python tests/live/run_search.py --goal "Product manager roles at consumer tech companies"
"""

import argparse
import csv
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

import report
from dotenv import dotenv_values
from scenarios import BACKGROUND, GOALS, LOCATION

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SRC = ROOT / "backend" / "src"


def dump(value):
    """Pydantic models inside the graph's state as plain JSON data."""
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {k: dump(v) for k, v in value.items()}
    return [dump(v) for v in value] if isinstance(value, list) else value


def run_pipeline(src: str, background: str, goal: str, location: str, jobs_only: bool) -> dict:
    """The final state of the graph in `src` (imported here: one process per version)."""
    sys.path.insert(0, src)
    import config
    from llm import get_llm
    from pipeline.graph import build_graph
    from schemas import SearchRequest

    request = SearchRequest(background=background, looking_for=goal, location=location)
    graph = build_graph(get_llm(), get_llm(config.RANK_MODEL))
    state: dict = {}
    for mode, chunk in graph.stream(
        {"request": request, "trace": []}, stream_mode=["custom", "values"]
    ):
        if mode == "custom":
            print(f"  {getattr(chunk, 'message', '')}", file=sys.stderr, flush=True)
            continue
        state = chunk
        if jobs_only and "ranked" in state:
            break  # The people search and the write-up come next.
    return dump(state)


def spent(usage_log: Path) -> float | None:
    if not usage_log.exists():
        return None
    with usage_log.open(encoding="utf-8", newline="") as f:
        return sum(float(row.get("cost_usd") or 0) for row in csv.DictReader(f))


def run_version(version: str, src: Path, goal: str, args: argparse.Namespace) -> dict:
    """One search in its own process, with its own database folder and usage log."""
    started = time.monotonic()
    with tempfile.TemporaryDirectory() as tmp:
        out, usage = Path(tmp) / "state.json", Path(tmp) / "usage.csv"
        job = {
            "src": str(src),
            "background": args.background,
            "goal": goal,
            "location": args.location,
            "jobs_only": args.jobs_only,
        }
        # This checkout's keys: another version's checkout has no `.env`.
        keys = {k: v for k, v in dotenv_values(ROOT / ".env").items() if v}
        env = keys | os.environ | {"DATABASE_DIR": tmp, "LLM_USAGE_LOG": str(usage)}
        command = [sys.executable, __file__, "--worker", str(out)]
        done = subprocess.run(
            command, env=env, input=json.dumps(job), stdout=subprocess.DEVNULL, text=True
        )
        state = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {}
        error = state.get("error", "") or ("" if done.returncode == 0 else "crashed, see above")
        seconds = time.monotonic() - started
        return {
            "version": version,
            "state": state,
            "error": error,
            "seconds": seconds,
            "cost_usd": spent(usage),
        }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    pick = parser.add_mutually_exclusive_group()
    pick.add_argument("--scenario", default="guess", help=f"{', '.join(GOALS)}, or all")
    pick.add_argument("--goal", help="your own search, instead of a scenario")
    parser.add_argument("--background-file", help="text file with your background")
    parser.add_argument("--location", default=LOCATION)
    parser.add_argument("--jobs-only", action="store_true", help="stop before the people search")
    parser.add_argument("--compare", metavar="SRC", help="backend/src of another version")
    parser.add_argument("--out", type=Path, default=HERE / "out")
    parser.add_argument("--worker", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not args.goal and args.scenario not in (*GOALS, "all"):
        parser.error(f"unknown scenario {args.scenario!r}: use {', '.join(GOALS)} or all")
    file = args.background_file
    args.background = Path(file).read_text(encoding="utf-8").strip() if file else BACKGROUND
    return args


def main() -> int:
    args = parse_args()
    if args.worker:
        state = run_pipeline(**json.load(sys.stdin))
        args.worker.write_text(json.dumps(state), encoding="utf-8")
        return 0
    if args.goal:
        goals = {"custom": args.goal}
    else:
        goals = GOALS if args.scenario == "all" else {args.scenario: GOALS[args.scenario]}
    versions = {"This checkout": SRC}
    if args.compare:
        versions = {"Compared version": Path(args.compare).resolve(), **versions}

    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / f"{datetime.now():%Y-%m-%d-%H%M%S}-{'-'.join(goals)}.md"
    sections, failed = [], False
    for name, goal in goals.items():
        runs = []
        for version, src in versions.items():
            print(f"{name}: {version}", file=sys.stderr, flush=True)
            runs.append(run_version(version, src, goal, args))
            failed |= bool(runs[-1]["error"])
        sections.append((name, goal, runs))
        # Rewritten after every goal, so an interrupted run keeps what it has.
        page = report.render(args.background, args.location, sections)
        path.write_text(page, encoding="utf-8")
        path.with_suffix(".json").write_text(json.dumps(sections, indent=1), encoding="utf-8")
    print(path)
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
