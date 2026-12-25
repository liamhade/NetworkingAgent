"""The `ty` pre-commit hook: type-check the backend against its own requirements.

`uvx` builds one cached environment holding ty and everything in
`backend/requirements.txt`, so no `backend/.venv` is needed. ty's settings are in
`backend/pyproject.toml`.
"""

import os
import subprocess
import sys

# Keep the ty version in step with backend/requirements-dev.txt.
COMMAND = [
    "uvx",
    *("--python", "3.12"),  # What deploys (Dockerfile).
    *("--with-requirements", "backend/requirements.txt"),
    *("--with", "pytest", "--with", "httpx"),  # Imported by the tests.
    "ty@1.5.0",
    *("check", "--project", "backend"),
]


def main() -> int:
    # pre-commit points VIRTUAL_ENV at the hook's own environment, and ty would look for
    # imports there instead of in the environment it is installed in.
    env = {name: value for name, value in os.environ.items() if name != "VIRTUAL_ENV"}
    return subprocess.run([*COMMAND, *sys.argv[1:]], env=env, check=False).returncode


if __name__ == "__main__":
    sys.exit(main())
