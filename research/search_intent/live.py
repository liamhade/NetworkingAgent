"""The search up to the ranking, on the real boards and models, for one version of the code.

Usage: python research/search_intent/live.py --src backend/src [--goals agents,biotech]

Runs plan -> find_jobs -> filter -> rank_jobs (no people search) for goals with one background,
and prints the plan, the counts and the ranked jobs. Run it for two versions close together: the
boards change. About $0.04 per goal. Nothing is saved.
"""

import argparse
import os
import sys
import tempfile
from pathlib import Path

from compare import BACKGROUND

GOALS = {
    "guess": "Software engineering roles, particularly in AI/LLM agent systems, full-stack "
    "development, or data engineering in the biological sciences.",
    "biotech": "Computational biology or bioinformatics roles at biotech companies working on "
    "immunology or oncology",
    "product": "Product manager roles at consumer tech companies",
    "museum": "Science education, exhibits or science communication roles at museums",
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--src", required=True)
    parser.add_argument("--goals", default=",".join(GOALS))
    args = parser.parse_args()
    os.environ["LLM_USAGE_LOG"] = str(Path(tempfile.gettempdir()) / "search_intent.csv")
    os.environ["DATABASE_DIR"] = tempfile.mkdtemp()
    sys.path.insert(0, str(Path(args.src).resolve()))
    import config
    from llm import get_llm
    from pipeline import steps
    from schemas import SearchRequest

    for name in args.goals.split(","):
        request = SearchRequest(
            background=BACKGROUND, looking_for=GOALS[name], location="New York, NY"
        )
        state: dict = {"request": request, "trace": []}
        for node, llm in (
            (steps.plan_node, get_llm()),
            (steps.find_jobs_node, None),
            (steps.filter_node, None),
            (steps.rank_jobs_node, get_llm(config.RANK_MODEL)),
        ):
            state |= node(state, llm) if llm else node(state)
            if state.get("error"):
                break
        plan = state.get("plan")
        print(f"\n## {name}")
        if plan:
            print("roles:", "; ".join(plan.role_titles))
            print("terms:", "; ".join(getattr(plan, "goal_terms", [])))
            print("builtin:", "; ".join(q.search for q in plan.builtin_jobs))
        print(
            "found",
            len(state.get("jobs", [])),
            "ranked from",
            len(state.get("postings", [])),
        )
        for r in state.get("ranked", []):
            goal, fit = (
                getattr(r, "goal_match", None),
                getattr(r, "background_fit", None),
            )
            sides = "" if goal is None else f" (goal {goal}, fit {fit})"
            print(
                f"{r.rank}. {r.score}{sides} | {r.job.company} | {r.job.title} | {r.reason}"
            )
        if state.get("error"):
            print("error:", state["error"][:200])


if __name__ == "__main__":
    main()
