"""Mask password and BEK arguments echoed in free-form text (logs, errors)."""

from __future__ import annotations

import re

# Matches "--user-password=VALUE", "--recovery-password VALUE" and the same
# forms for --bekfile, keeping the option and its separator intact.
_SECRET_ARG_RE = re.compile(
    r"(?P<option>--(?:user|recovery)-password|--bekfile)(?P<separator>=|[ \t]+)\S+"
)


def redact_secrets(text: str) -> str:
    """Return *text* with the value after any secret-bearing option masked."""
    return _SECRET_ARG_RE.sub(r"\g<option>\g<separator>***", text)
