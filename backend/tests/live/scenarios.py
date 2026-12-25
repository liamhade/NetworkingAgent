"""The searches a live run can use: one made-up background and several goals.

Add a goal here to keep it for later runs; `run_search.py --goal "..."` runs one without saving.
"""

BACKGROUND = (
    "I am a Software Engineer since November 2025. I built an agentic chat interface with "
    "LangGraph and self-hosted LLMs and sped up a BOM calculation with a graph data structure. "
    "Before that I was a research technician in a university biology lab, where I wrote a Python "
    "module for sequencing bias analysis. Skills: Python, pandas, C++, React, TypeScript, AWS, "
    "Docker, RAG. BA in Computer Science, June 2025."
)
LOCATION = "New York, NY"

GOALS = {
    # What the resume parser guesses from the background: broad, and close to it.
    "guess": "Software engineering roles, particularly in AI/LLM agent systems, full-stack "
    "development, or data engineering in the biological sciences.",
    "biotech": "Computational biology or bioinformatics roles at biotech companies working on "
    "immunology or oncology",
    "product": "Product manager roles at consumer tech companies",
    "museum": "Science education, exhibits or science communication roles at museums",
}
