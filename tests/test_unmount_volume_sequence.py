"""
Tests for the volume unmount escalation order.

Overall purpose:
  A read/write volume that was just written to can still be busy, so the
  volume unmount flushes with sync, tries umount, tries a plain diskutil
  unmount (which waits for Spotlight/Finder), and only then forces — with a
  warning about recently written files.

Requirements:
  pytest.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from dislocker_ui.deps import DepsStatus
from dislocker_ui.session import MountSession
from dislocker_ui.unmount_steps import _unmount_ntfs

_MOUNT = "/Volumes/DislockerUI"
_FUSE = Path(tempfile.gettempdir()) / "dislocker-ui-sequence"
_UMOUNT = "/bin/umount"
_DISKUTIL = "/bin/diskutil"
_SYNC = ["/bin/sync"]


def _deps() -> DepsStatus:
    return DepsStatus(
        dislocker_fuse="/bin/dislocker-fuse",
        hdiutil="/bin/hdiutil",
        diskutil=_DISKUTIL,
        umount=_UMOUNT,
        ntfs3g="/bin/ntfs-3g",
    )


def _session() -> MountSession:
    return MountSession(
        volume="/dev/disk2s1",
        fuse_mount=str(_FUSE),
        dislocker_file=str(_FUSE / "dislocker-file"),
        raw_disk="/dev/disk9",
        ntfs_mount=_MOUNT,
        readonly=False,
        used_ntfs3g=False,
        elevated=False,
    )


def _recorder(results: list[tuple[int, str]]) -> tuple[MagicMock, list[list[str]]]:
    """Fake subprocess.run: record argv and return the next scripted result."""
    calls: list[list[str]] = []
    scripted = iter(results)

    def _fake(cmd: list[str], **_kwargs: object) -> MagicMock:
        calls.append(list(cmd))
        returncode, stderr = next(scripted)
        return MagicMock(returncode=returncode, stdout="", stderr=stderr)

    return MagicMock(side_effect=_fake), calls


def _unmount(run: MagicMock, logs: list[str]) -> list[str]:
    """Run the volume step; ownership checks are covered by other tests."""
    with (
        patch(
            "dislocker_ui.unmount_steps._mount_table",
            return_value={_MOUNT: "dislocker-fuse@macfuse0"},
        ),
        patch("dislocker_ui.unmount_steps.subprocess.run", run),
    ):
        return _unmount_ntfs(_deps(), _session(), logs.append, images={})


def test_volume_unmount_stops_at_plain_diskutil() -> None:
    """A plain diskutil unmount succeeds without ever forcing."""
    run, calls = _recorder([(0, ""), (1, "Resource busy"), (0, "")])
    logs: list[str] = []
    assert _unmount(run, logs) == []
    assert calls == [
        _SYNC,
        [_UMOUNT, _MOUNT],
        [_DISKUTIL, "unmount", _MOUNT],
    ]
    assert not any("force" in cmd for cmd in calls)
    assert not any("forcing" in line for line in logs)


def test_volume_unmount_forces_only_after_both_fail() -> None:
    """Force runs last and warns that written files need checking."""
    run, calls = _recorder([(0, ""), (1, "busy"), (1, "busy"), (0, "")])
    logs: list[str] = []
    assert _unmount(run, logs) == []
    assert len(calls) == 4
    assert calls[-1] == [_DISKUTIL, "unmount", "force", _MOUNT]
    warnings = [line for line in logs if "forcing the unmount" in line]
    assert warnings
    assert "Verify recently written files" in warnings[0]
    # The warning is logged before the force command is attempted.
    assert logs.index(warnings[0]) < logs.index(f"{_DISKUTIL} unmount force {_MOUNT}")
    # Both earlier attempts failed, in order, before the force was reached.
    assert any(line.startswith(f"{_UMOUNT} failed") for line in logs)
    assert any(line.startswith(f"{_DISKUTIL} failed") for line in logs)


def test_volume_unmount_syncs_before_unmounting() -> None:
    """sync flushes first and is not part of the fallback chain."""
    run, calls = _recorder([(0, ""), (0, "")])
    logs: list[str] = []
    assert _unmount(run, logs) == []
    assert calls == [_SYNC, [_UMOUNT, _MOUNT]]
    assert logs.index("/bin/sync") < logs.index(f"{_UMOUNT} {_MOUNT}")


def test_volume_unmount_continues_when_sync_hangs() -> None:
    """A hung flush is logged, not allowed to abort the unmount."""
    from dislocker_ui.runner import RunnerError

    calls: list[tuple[list[str], dict[str, object]]] = []

    def _fake_run(cmd: list[str], _log: object, **kwargs: object) -> MagicMock:
        calls.append((list(cmd), dict(kwargs)))
        if cmd == _SYNC:
            raise RunnerError("Command timed out after 10 seconds: /bin/sync")
        return MagicMock(returncode=0)

    logs: list[str] = []
    with (
        patch(
            "dislocker_ui.unmount_steps._mount_table",
            return_value={_MOUNT: "dislocker-fuse@macfuse0"},
        ),
        patch("dislocker_ui.unmount_steps._run", side_effect=_fake_run),
    ):
        assert _unmount_ntfs(_deps(), _session(), logs.append, images={}) == []
    assert [cmd for cmd, _kwargs in calls] == [_SYNC, [_UMOUNT, _MOUNT]]
    # The flush is best-effort and bounded; the umount keeps the default timeout.
    assert calls[0][1] == {"check": False, "timeout": 10}
    assert calls[1][1] == {"check": True}
    assert any("sync failed" in line for line in logs)
