"""Mask password and BEK arguments echoed in free-form text (logs, errors)."""

from __future__ import annotations

import re

# Matches "--user-password=VALUE", "--recovery-password VALUE" and the same
# forms for --bekfile, keeping the option and its separator intact. The value
# runs to the end of the line because a password may contain spaces, so there
# is no reliable token boundary in free-form text.
_SECRET_ARG_RE = re.compile(
    r"(?P<option>--(?:user|recovery)-password|--bekfile)(?P<separator>=|[ \t]+)[^\n]*"
)


def redact_secrets(text: str) -> str:
    """Return *text* with the value after any secret-bearing option masked."""
    return _SECRET_ARG_RE.sub(r"\g<option>\g<separator>***", text)
