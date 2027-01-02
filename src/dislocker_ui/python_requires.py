"""
Minimum Python version gate for direct launches.

Launchers invoke ``python3 -m dislocker_ui`` (or the privileged entry) without
reading ``requires-python`` from package metadata. Fail fast with an actionable
message instead of a cryptic import error (for example ``StrEnum`` on 3.10).
"""

from __future__ import annotations

import sys

MIN_PYTHON = (3, 11)


def require_python() -> None:
    """Exit non-zero when the running interpreter is below :data:`MIN_PYTHON`."""
    if sys.version_info < MIN_PYTHON:
        major, minor = MIN_PYTHON
        running = f"{sys.version_info[0]}.{sys.version_info[1]}"
        print(
            f"dislocker-ui requires Python {major}.{minor} or newer "
            f"(this interpreter is {running}).\n"
            "Install a current Python via python.org or Homebrew "
            "(for example `brew install python@3.12`) and ensure `python3` "
            "points at it, or invoke that interpreter explicitly.",
            file=sys.stderr,
        )
        raise SystemExit(1)
