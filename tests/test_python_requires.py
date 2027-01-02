"""Tests for the minimum-Python startup gate."""

from __future__ import annotations

import sys

import pytest

from dislocker_ui.python_requires import MIN_PYTHON, require_python


def test_require_python_accepts_current() -> None:
    require_python()


def test_require_python_rejects_310(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "version_info", (3, 10, 0))
    with pytest.raises(SystemExit) as exc_info:
        require_python()
    assert exc_info.value.code == 1
    err = capsys.readouterr().err
    major, minor = MIN_PYTHON
    assert f"Python {major}.{minor}" in err
    assert "3.10" in err
