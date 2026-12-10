"""Normalize and check a BitLocker recovery password before dislocker sees it."""

from __future__ import annotations

import re

_GROUPS = 8
_GROUP_LEN = 6
_SEPARATORS = re.compile(r"[\s\-]+")


class RecoveryKeyError(ValueError):
    """The recovery password is malformed. The message never contains the key."""


def normalize_recovery_password(raw: str) -> str:
    """
    Return *raw* as ``XXXXXX-XXXXXX-…`` (8 groups of 6 digits).

    Spaces, dashes and pasted newlines are accepted anywhere. Each group must
    be a multiple of 11 below 720896, the check BitLocker itself applies, so
    a typo is reported with its group number instead of a bare dislocker
    failure.
    """
    if not isinstance(raw, str):
        raise RecoveryKeyError("Recovery password must be text.")
    digits = _SEPARATORS.sub("", raw)
    # Empty input falls through to the length check, which says 48 digits;
    # non-empty text that is not ASCII digits is a different mistake.
    if digits and (not digits.isdigit() or not digits.isascii()):
        raise RecoveryKeyError("Recovery password may contain only digits, dashes and spaces.")
    if len(digits) != _GROUPS * _GROUP_LEN:
        raise RecoveryKeyError(
            f"Recovery password needs 48 digits (8 groups of 6); got {len(digits)}."
        )
    groups = [digits[i : i + _GROUP_LEN] for i in range(0, len(digits), _GROUP_LEN)]
    for number, group in enumerate(groups, start=1):
        value = int(group)
        # `value % 11` is exactly BitLocker's per-group check digit:
        # (d0-d1+d2-d3+d4) % 11 == d5 is the same congruence, because
        # 10 == -1 (mod 11). dislocker's extra checksum check is redundant.
        if value % 11 != 0 or value // 11 > 0xFFFF:
            raise RecoveryKeyError(
                f"Recovery password group {number} is not valid. Check it for a typo."
            )
    return "-".join(groups)
