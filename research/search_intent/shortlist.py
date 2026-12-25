"""How many of the jobs a user asked for survive the 30-job shortlist? (No LLM, no network.)

Usage (repo root, backend venv): python research/search_intent/shortlist.py

Synthetic pools of 90 jobs: 18 the user asked for, 72 that only look like their background
(software and data engineering). `goal_terms=[]` is the old order (title overlap with the
planned roles), so both columns come from the same code. The titles and terms are made up;
the "AI agents" role titles are what the real planner answered for that goal.
"""

import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend" / "src"))

from pipeline.state import Job  # noqa: E402
from pipeline.steps.filter import filter_jobs  # noqa: E402
from schemas import SearchRequest  # noqa: E402

BACKGROUND = (
    "I am a Software Engineer since November 2025. Python, C++, React, LangGraph, RAG."
)
WANTED, POOL, KEEP, SEEDS = 18, 90, 30, 200
OTHER = [
    "Software Engineer", "Data Engineer", "Software Engineer, Backend", "Data Platform Engineer",
    "Software Engineer II, Payments", "AI Data Engineer", "Frontend Engineer",
]  # fmt: skip
CASES = {
    "biotech": (
        "Computational biology or bioinformatics roles in immunology or oncology",
        ["Software Engineer", "Bioinformatics Engineer", "Data Engineer"],
        ["bioinformatics", "computational biology", "immunology", "oncology", "genomics"],
        [
            "Computational Biologist I", "Bioinformatics Scientist", "Bioinformatics Analyst",
            "Associate Scientist, Computational Immunology", "Genomics Data Analyst",
            "Research Associate, Tumor Profiling",
        ],
    ),
    "AI agents": (
        "AI/LLM agent roles",
        ["Software Engineer", "AI Engineer", "Data Engineer"],
        ["LLM", "agents", "applied AI", "generative AI"],
        [
            "Applied AI, Agents", "LLM Engineer", "Member of Technical Staff, Agents",
            "Forward Deployed Engineer, LLM", "AI Engineer", "Agent Platform Developer",
        ],
    ),
}  # fmt: skip


def survivors(case: tuple, terms: list[str]) -> float:
    goal, roles, _, titles = case
    request = SearchRequest(
        background=BACKGROUND, looking_for=goal, location="New York, NY"
    )
    total = 0
    for seed in range(SEEDS):
        rng = random.Random(seed)
        jobs = [
            Job(
                id=f"{'wanted' if i < WANTED else 'other'}{i}",
                source="builtin_jobs",
                title=rng.choice(titles if i < WANTED else OTHER),
                url=f"https://example.com/{i}",
                company=f"Company {i}",
                location="New York, NY",
                posted_at=f"2026-12-{rng.randint(1, 24):02d}",
            )
            for i in range(POOL)
        ]
        rng.shuffle(jobs)
        kept, _ = filter_jobs(jobs, request, roles, "New York, NY", KEEP, terms)
        total += sum(j.id.startswith("wanted") for j in kept)
    return total / SEEDS


def main() -> None:
    print(
        f"Wanted jobs kept, of {WANTED} (a random pick keeps {WANTED * KEEP / POOL:.0f})"
    )
    print("| Goal | Before | After |\n|---|---|---|")
    for name, case in CASES.items():
        print(
            f"| {name} | {survivors(case, []):.1f} | {survivors(case, case[2]):.1f} |"
        )


if __name__ == "__main__":
    main()
