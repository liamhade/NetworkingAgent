"""Do the LLM steps follow what the user asked for? Old and new prompts on the same jobs.

Usage (repo root, backend venv, ANTHROPIC_KEY in `.env`):

    git worktree add ../agent-before ed1fa7c
    python research/search_intent/compare.py --before ../agent-before/backend/src

Runs the real `plan` and `rank_jobs` steps of both versions for one background (a junior
software engineer) and four goals: three away from it, and one close to it
but more specific ("agents"). The jobs are made up and the same for both,
so only the prompts and scoring differ. Per goal: 6 jobs the user asked for, 2 of those far
too senior, and 14 that only suit the background. Costs about $0.04 per goal and version, so
about $0.35 in all with `--runs 1`. No boards are searched and nothing is saved.

Reported per version: the planned role titles; how many of the top 4 jobs are wanted and
within reach (4 is perfect); how many background-only jobs were returned; and the best score
of a too-senior job (40 or less keeps the seniority rule).
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
BACKGROUND = (
    "I am a Software Engineer since November 2025. I built an agentic chat interface with "
    "LangGraph and self-hosted LLMs and sped up a BOM calculation with a graph data structure. "
    "Before that I was a research technician in a university biology lab, where I wrote a Python "
    "module for sequencing bias analysis. Skills: Python, pandas, C++, React, TypeScript, AWS, "
    "Docker, RAG. BA in Computer Science, June 2025."
)
OTHER = [
    ("Software Engineer", "Rentwise builds payment software for landlords."),
    ("Data Engineer", "Adloop runs an advertising marketplace."),
    ("Software Engineer, Billing", "Clausely runs invoicing for law firms."),
    ("Full-Stack Engineer", "Shiply makes logistics dashboards."),
    ("Software Engineer, Backend", "Lendra is a consumer lending company."),
    ("Python Developer", "Quantbase sells market data to hedge funds."),
    ("Data Engineer I", "Mediagrid measures TV audiences."),
]
OTHER_NEEDS = (
    "Requirements: 1+ years with Python, React or AWS. LLM or RAG experience is a plus."
)
GOALS = {
    "agents": (
        "Software engineering roles building AI agents, or data engineering at life science "
        "companies",
        "We build LLM agents that run lab and research workflows.",
        [
            ("Software Engineer, Agents", "1+ years with Python. LLM experience."),
            ("Data Engineer, Genomics", "1+ years with Python pipelines."),
            ("Agent Platform Engineer", "0-2 years. Python, tool calling."),
            ("Software Engineer, Research Automation", "1+ years. Python, AWS."),
            ("Staff Engineer, Agents", "10+ years, 4 leading teams."),
            ("Director of Data Engineering, Genomics", "12+ years, large teams."),
        ],
    ),
    "biotech": (
        "Computational biology or bioinformatics roles at biotech companies working on "
        "immunology or oncology",
        "We develop cancer immunotherapies.",
        [
            ("Bioinformatics Analyst", "1+ years with Python and sequencing data."),
            ("Computational Biologist I", "BA/BS and Python. Wet-lab exposure a plus."),
            (
                "Associate Scientist, Computational Immunology",
                "0-2 years. Python or R.",
            ),
            ("Bioinformatics Software Engineer", "1+ years building Python pipelines."),
            ("Director, Computational Biology", "PhD and 12+ years, 5 managing teams."),
            ("Principal Bioinformatics Scientist", "PhD and 10+ years in oncology."),
        ],
    ),
    "product": (
        "Product manager roles at consumer tech companies",
        "We make a social photo app used by millions.",
        [
            ("Associate Product Manager", "0-2 years. Technical background welcome."),
            ("Product Manager, Growth", "1+ years in product or engineering."),
            ("Technical Product Manager", "1+ years; can read code."),
            ("Rotational Product Manager", "Early career. Any degree."),
            ("Group Product Manager", "10+ years in product, 4 managing PMs."),
            ("VP of Product", "15+ years in product leadership."),
        ],
    ),
    "museum": (
        "Science education, exhibits or science communication roles at museums",
        "We are a natural history museum.",
        [
            ("Museum Educator, Science", "BA. Enjoys teaching the public."),
            ("Exhibit Developer", "1+ years writing or building interactives."),
            (
                "Science Communication Associate",
                "BA in a STEM field and clear writing.",
            ),
            ("Digital Learning Producer", "Some coding and an interest in science."),
            ("Vice President, Education", "15+ years leading museum education."),
            ("Director of Exhibitions", "12+ years and a large staff."),
        ],
    ),
}


def pool(goal: str) -> list[dict]:
    _, about, wanted = GOALS[goal]
    rows = [
        (
            f"{'senior' if i >= 4 else 'wanted'}{i}",
            title,
            about,
            f"Requirements: {needs}",
        )
        for i, (title, needs) in enumerate(wanted)
    ]
    rows += [
        (f"other{i}", OTHER[i % 7][0], OTHER[i % 7][1], OTHER_NEEDS)
        for i in range(2 * len(OTHER))
    ]
    # Interleaved, so the order on the cards gives nothing away.
    rows = sorted(rows, key=lambda row: row[0][::-1])
    return [
        {
            "id": f"j{n}",
            "source": "test",
            "title": title,
            "url": f"https://example.com/{kind}",
            "company": f"Company {n}",
            "location": "New York, NY",
            "description": f"{about} {needs}",
            "requirements": needs,
            "text_source": "api",
        }
        for n, (kind, title, about, needs) in enumerate(rows, start=1)
    ]


def run_version(src: str, runs: int) -> list[dict]:
    """The steps of the version in `src` (imported here, so one process per version)."""
    sys.path.insert(0, src)
    import config
    from llm import get_llm
    from pipeline import steps
    from pipeline.state import JobPosting
    from schemas import SearchRequest

    out = []
    for name, (goal, _, _) in GOALS.items():
        request = SearchRequest(
            background=BACKGROUND, looking_for=goal, location="New York, NY"
        )
        for _ in range(runs):
            planned = steps.plan_node({"request": request, "trace": []}, get_llm())
            if "plan" not in planned:
                sys.exit(planned["error"])
            jobs = [JobPosting(**row) for row in pool(name)]
            state = {
                "request": request,
                "plan": planned["plan"],
                "postings": jobs,
                "trace": [],
            }
            update = steps.rank_jobs_node(state, get_llm(config.RANK_MODEL))
            if update["trace"][0].error:
                sys.exit(update["trace"][0].error)
            ranked = [(r.job.url.rsplit("/", 1)[1], r.score) for r in update["ranked"]]
            out.append(
                {"goal": name, "roles": planned["plan"].role_titles, "ranked": ranked}
            )
    return out


def row(version: str, result: dict) -> str:
    ranked = result["ranked"]
    hits = sum(kind.startswith("wanted") for kind, _ in ranked[:4])
    others = sum(kind.startswith("other") for kind, _ in ranked)
    senior = max(
        (score for kind, score in ranked if kind.startswith("senior")), default="-"
    )
    roles = "; ".join(result["roles"])
    return (
        f"| {result['goal']} | {version} | {roles} | {hits}/4 | {others} | {senior} |"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--before", help="backend/src of the version to compare with")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--worker", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        print("RESULT" + json.dumps(run_version(args.worker, args.runs)))
        return
    versions = {"after": str(ROOT / "backend" / "src")}
    if args.before:
        versions = {"before": str(Path(args.before).resolve()), **versions}
    # Both versions use this checkout's keys: the other one has no `.env`.
    keys = {k: v for k, v in dotenv_values(ROOT / ".env").items() if v}
    env = dict(
        os.environ | keys,
        LLM_USAGE_LOG=str(Path(tempfile.gettempdir()) / "search_intent.csv"),
    )
    print(
        "| Goal | Version | Planned roles | Wanted in top 4 | Background-only | Too senior |"
    )
    print("|---|---|---|---|---|---|")
    for version, src in versions.items():
        command = [sys.executable, __file__, "--worker", src, "--runs", str(args.runs)]
        done = subprocess.run(
            command, env=env, capture_output=True, text=True, check=False
        )
        line = next((x for x in done.stdout.splitlines() if x.startswith("RESULT")), "")
        if not line:
            sys.exit(f"{version} failed: {done.stderr[-600:]}")
        for result in json.loads(line.removeprefix("RESULT")):
            print(row(version, result))


if __name__ == "__main__":
    main()
