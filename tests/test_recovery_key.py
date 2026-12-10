"""Recovery password normalization and its use in the dislocker argv."""

from __future__ import annotations

import re
import tempfile
from pathlib import Path

import pytest

from dislocker_ui.deps import DepsStatus
from dislocker_ui.recovery_key import RecoveryKeyError, normalize_recovery_password
from dislocker_ui.runner import (
    MountRequest,
    RunnerError,
    UnlockMethod,
    _build_dislocker_cmd,
    _normalize_recovery_secret,
)

# Every group is a multiple of 11 below 720896.
VALID = "000011-000022-000033-000044-000055-000066-000077-720885"


@pytest.mark.parametrize(
    "raw",
    [
        VALID,
        VALID.replace("-", ""),
        VALID.replace("-", " "),
        f"  {VALID}\n",
        VALID.replace("-", "--"),
    ],
)
def test_accepts_common_spellings(raw: str) -> None:
    assert normalize_recovery_password(raw) == VALID


@pytest.mark.parametrize(
    ("raw", "fragment"),
    [
        (VALID[:-1], "48 digits"),
        (VALID + "1", "48 digits"),
        ("", "48 digits"),
        (" - \t", "48 digits"),
        (VALID.replace("000022", "000023"), "group 2"),
        (VALID.replace("720885", "720896"), "group 8"),
        (VALID.replace("0", "O", 1), "only digits"),
        ("\u0660" * 48, "only digits"),
    ],
)
def test_rejects_typos_without_echoing_the_key(raw: str, fragment: str) -> None:
    with pytest.raises(RecoveryKeyError, match=fragment) as info:
        normalize_recovery_password(raw)
    # An echoed key would surface as a run of six digits; none may appear.
    assert not re.search(r"\d{6}", str(info.value))


def _req(method: UnlockMethod, secret: str) -> MountRequest:
    return MountRequest(volume="/dev/disk9s1", method=method, secret=secret, readonly=True)


def test_divisibility_rule_covers_bitlocker_check_digit() -> None:
    """Every in-range multiple of 11 satisfies dislocker's check digit.

    dislocker's valid_block() also checks (d0-d1+d2-d3+d4) % 11 == d5, which
    is the same congruence as divisibility by 11 (10 == -1 mod 11). So the
    normalizer's % 11 test already rejects exactly the same groups.
    """
    for value in range(0x10000):
        group = f"{value * 11:06d}"
        digits = [int(char) for char in group]
        check_digit = (digits[0] - digits[1] + digits[2] - digits[3] + digits[4]) % 11
        assert check_digit == digits[5], group
    top = "720885"
    assert normalize_recovery_password(top * 8) == "-".join([top] * 8)


def test_runner_normalizes_recovery_secret() -> None:
    req = _normalize_recovery_secret(_req(UnlockMethod.RECOVERY_PASSWORD, VALID.replace("-", " ")))
    assert req.secret == VALID


def test_runner_reports_bad_recovery_key_as_runner_error() -> None:
    req = _req(UnlockMethod.RECOVERY_PASSWORD, "100000" * 8)
    with pytest.raises(RunnerError, match="group 1"):
        _normalize_recovery_secret(req)


def test_rejects_non_text_input() -> None:
    with pytest.raises(RecoveryKeyError, match="text"):
        normalize_recovery_password(123)  # type: ignore[arg-type]


def test_runner_leaves_user_password_untouched() -> None:
    req = _req(UnlockMethod.USER_PASSWORD, " 1234 ")
    assert _normalize_recovery_secret(req) is req


def test_dislocker_argv_reports_errors() -> None:
    deps = DepsStatus.__new__(DepsStatus)
    object.__setattr__(deps, "dislocker_fuse", "/opt/local/sbin/dislocker-fuse")
    cmd = _build_dislocker_cmd(
        deps,
        _req(UnlockMethod.RECOVERY_PASSWORD, VALID),
        Path(tempfile.gettempdir()) / "x",
    )
    assert cmd[:4] == ["/opt/local/sbin/dislocker-fuse", "-v", "-V", "/dev/disk9s1"]
    assert "-vv" not in cmd
