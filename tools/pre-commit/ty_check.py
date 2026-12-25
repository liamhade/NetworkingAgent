"""The `ty` pre-commit hook: type-check the backend against its own requirements.

`uvx` builds one cached environment holding ty and everything in
`backend/requirements.txt`, so no `backend/.venv` is needed. ty's settings are in
`backend/pyproject.toml`.
"""

import subprocess
import sys

# Runs inside that environment and points ty at it. Left to itself ty would look for imports
# in `backend/.venv`, or in the environment pre-commit runs this script from.
RUN_TY = (
    "import subprocess, sys; "
    "sys.exit(subprocess.run(['ty', 'check', '--project', 'backend', "
    "'--python', sys.prefix, *sys.argv[1:]]).returncode)"
)

COMMAND = [
    "uvx",
    *("--python", "3.12"),  # What deploys (Dockerfile).
    *("--with-requirements", "backend/requirements.txt"),
    *("--with", "pytest", "--with", "httpx"),  # Imported by the tests.
    *("--from", "ty==1.5.0"),  # Keep in step with backend/requirements-dev.txt.
    *("python", "-c", RUN_TY),
]


if __name__ == "__main__":
    sys.exit(subprocess.run([*COMMAND, *sys.argv[1:]], check=False).returncode)
