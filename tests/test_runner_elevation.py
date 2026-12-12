"""
Focused tests for runner elevation facade and BEK canonicalization.

Overall purpose:
  Verify mount/unmount dispatch to elevate when needed, ntfs-3g option assembly
  (covered in test_runner_ntfs), and BEK absolute-path handling — all mocked.

Requirements:
  pytest.
"""

from __future__ import annotations

import contextlib
import os
import subprocess
import sys
import tempfile
import threading
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from dislocker_ui.deps import DepsStatus
from dislocker_ui.mount_policy import (
    allocate_privileged_fuse_path,
    remove_empty_privileged_staging_parents,
)
from dislocker_ui.runner import (
    MountRequest,
    RunnerError,
    UnlockMethod,
    _best_effort_cleanup,
    _canonicalize_bek_secret,
    _diagnostic_log_path,
    _fuse_popen_kwargs,
    _PipeDrain,
    _prepare_fuse_mount,
    _wait_for_file,
    mount_volume,
    unmount_volume,
)
from dislocker_ui.session import MountSession

_TMP = Path(tempfile.gettempdir())


def _fake_elevation_transaction(session_path: Path, log_path: Path):
    """Return a callable matching elevate.elevation_transaction for facade tests."""

    @contextlib.contextmanager
    def _cm() -> Iterator[tuple[Path, Path]]:
        yield session_path, log_path

    return _cm


def _deps() -> DepsStatus:
    return DepsStatus(
        dislocker_fuse="/bin/dislocker-fuse",
        hdiutil="/bin/hdiutil",
        diskutil="/bin/diskutil",
        umount="/bin/umount",
        ntfs3g="/bin/ntfs-3g",
    )


def _log(_message: str) -> None:
    """Discard log output in runner facade tests."""


def test_mount_dispatches_to_elevate_when_needed() -> None:
    """Unprivileged Darwin path calls run_elevated_mount, not in-process."""
    req = MountRequest(
        volume="/dev/disk2s1",
        method=UnlockMethod.USER_PASSWORD,
        secret="x",
        readonly=True,
    )
    session = MagicMock(spec=MountSession)
    with (
        patch("dislocker_ui.elevate.needs_elevation", return_value=True),
        patch("dislocker_ui.runner.load_session", return_value=None),
        patch(
            "dislocker_ui.elevate.elevation_transaction",
            _fake_elevation_transaction(_TMP / "s.json", _TMP / "l.log"),
        ),
        patch("dislocker_ui.elevate.run_elevated_mount", return_value=session) as elev,
        patch("dislocker_ui.runner._mount_in_process") as inproc,
    ):
        result = mount_volume(req, _deps(), lambda _m: None)
    assert result is session
    elev.assert_called_once()
    inproc.assert_not_called()


_RECOVERY_KEY = "000011-000022-000033-000044-000055-000066-000077-720885"


def test_mount_rejects_malformed_recovery_key_before_elevating() -> None:
    """A bad recovery password fails before any administrator prompt."""
    req = MountRequest(
        volume="/dev/disk2s1",
        method=UnlockMethod.RECOVERY_PASSWORD,
        secret="1234",
        readonly=True,
    )
    deps = _deps()
    with (
        patch("dislocker_ui.elevate.needs_elevation", return_value=True),
        patch("dislocker_ui.elevate.run_elevated_mount") as elev,
        patch("dislocker_ui.elevate.elevation_transaction") as txn,
        pytest.raises(RunnerError, match="48 digits"),
    ):
        mount_volume(req, deps, _log)
    elev.assert_not_called()
    txn.assert_not_called()


def test_mount_normalizes_recovery_key_before_elevating() -> None:
    """The elevated request carries the canonical dashed recovery password."""
    req = MountRequest(
        volume="/dev/disk2s1",
        method=UnlockMethod.RECOVERY_PASSWORD,
        secret=_RECOVERY_KEY.replace("-", ""),
        readonly=True,
    )
    session = MagicMock(spec=MountSession)
    deps = _deps()
    with (
        patch("dislocker_ui.elevate.needs_elevation", return_value=True),
        patch("dislocker_ui.runner.load_session", return_value=None),
        patch(
            "dislocker_ui.elevate.elevation_transaction",
            _fake_elevation_transaction(_TMP / "s.json", _TMP / "l.log"),
        ),
        patch("dislocker_ui.elevate.run_elevated_mount", return_value=session) as elev,
    ):
        assert mount_volume(req, deps, _log) is session
    assert elev.call_args.args[0].secret == _RECOVERY_KEY


def test_mount_rejects_active_session_before_elevating() -> None:
    """An active session raises before any admin prompt is requested."""
    req = MountRequest(
        volume="/dev/disk2s1",
        method=UnlockMethod.USER_PASSWORD,
        secret="x",
        readonly=True,
    )
    existing = MountSession(
        volume="/dev/disk2s1",
        fuse_mount=str(_TMP / "f"),
        dislocker_file=str(_TMP / "f" / "dislocker-file"),
        raw_disk="/dev/disk9",
        ntfs_mount="/Volumes/X",
        readonly=True,
        used_ntfs3g=True,
        elevated=True,
    )
    deps = _deps()
    with (  # noqa: SIM117 (keep pytest.raises scoped to the single call under test)
        patch("dislocker_ui.elevate.needs_elevation", return_value=True),
        patch("dislocker_ui.runner.load_session", return_value=existing),
        patch("dislocker_ui.elevate.run_elevated_mount") as elev,
        patch("dislocker_ui.elevate.elevation_transaction") as txn,
    ):
        with pytest.raises(RunnerError, match="already active"):
            mount_volume(req, deps, lambda _m: None)
    elev.assert_not_called()
    txn.assert_not_called()


def test_mount_rejects_legacy_session_before_elevating() -> None:
    """A pre-versioned session cannot be overwritten by a new elevated mount."""
    req = MountRequest(
        volume="/dev/disk2s1",
        method=UnlockMethod.USER_PASSWORD,
        secret="x",
        readonly=True,
    )
    deps = _deps()
    with (
        patch("dislocker_ui.elevate.needs_elevation", return_value=True),
        patch("dislocker_ui.runner.load_session", return_value=None),
        patch("dislocker_ui.runner.legacy_session_present", return_value=True),
        patch("dislocker_ui.elevate.run_elevated_mount") as elev,
        pytest.raises(RunnerError, match=r"pre-0\.3\.0"),
    ):
        mount_volume(req, deps, _log)
    elev.assert_not_called()


def test_unmount_rejects_legacy_session_with_recovery_guidance() -> None:
    """An unversioned session record is not treated as absent mount state."""
    deps = _deps()
    with (
        patch("dislocker_ui.elevate.needs_elevation", return_value=False),
        patch("dislocker_ui.runner.load_session", return_value=None),
        patch("dislocker_ui.runner.legacy_session_present", return_value=True),
        pytest.raises(RunnerError, match=r"pre-0\.3\.0"),
    ):
        unmount_volume(deps, _log)


def test_unmount_uses_canonical_path_for_all_cleanup_state() -> None:
    """A Darwin unmount cleans the same canonical state file it loaded."""
    canonical = Path("/var/db/dislocker-ui/501/active_session.json")
    fuse_mount = str(Path(tempfile.gettempdir()) / "dislocker-ui-test")
    session = MountSession(
        volume="/dev/disk2s1",
        fuse_mount=fuse_mount,
        dislocker_file=fuse_mount + "/dislocker-file",
        raw_disk="/dev/disk9",
        ntfs_mount="/Volumes/X",
        readonly=True,
        used_ntfs3g=True,
    )
    with (
        patch("dislocker_ui.elevate.needs_elevation", return_value=True),
        patch("dislocker_ui.runner.active_session_path_for_user", return_value=canonical),
        patch("dislocker_ui.runner.load_session", return_value=session),
        patch("dislocker_ui.runner._unmount_ntfs", return_value=[]),
        patch("dislocker_ui.runner._detach_raw_disk", return_value=[]),
        patch("dislocker_ui.runner._unmount_fuse", return_value=[]),
        patch("dislocker_ui.runner._remove_fuse_dir", return_value=[]) as remove_fuse,
        patch("dislocker_ui.runner._remove_empty_ntfs_dir", return_value=[]),
        patch("dislocker_ui.runner.clear_session") as clear,
    ):
        unmount_volume(_deps(), lambda _m: None)
    assert remove_fuse.call_args.kwargs["session_path"] == canonical
    clear.assert_called_once_with(canonical)


def test_elevated_fuse_failure_names_the_diagnostic_log() -> None:
    """Elevated FUSE failures preserve a useful diagnostic location."""
    proc = MagicMock()
    proc.poll.return_value = 1
    proc.stdout = None
    with pytest.raises(RunnerError, match=r"operation\.log"):
        _wait_for_file(
            _TMP / "missing-dislocker-file",
            proc,
            lambda _m: None,
            timeout_s=1,
            diagnostic_log_path=Path("/var/db/dislocker-ui/501/operation.log"),
        )


def test_privileged_staging_is_private_and_empty_parents_are_removed(tmp_path: Path) -> None:
    """Privileged staging is mode 0700 and leaves no empty per-user parents."""
    session_path = tmp_path / "501" / "active_session.json"
    staging = tmp_path / "staging" / "501"
    staging.mkdir(parents=True, mode=0o755)
    fuse_path = allocate_privileged_fuse_path(session_path, 501)
    assert fuse_path.parent.stat().st_mode & 0o777 == 0o700
    fuse_path.rmdir()
    remove_empty_privileged_staging_parents(fuse_path, session_path)
    assert not staging.exists()
    assert not staging.parent.exists()


def test_mount_in_process_when_already_root() -> None:
    """When needs_elevation is false, in-process path runs."""
    req = MountRequest(
        volume="/dev/disk2s1",
        method=UnlockMethod.USER_PASSWORD,
        secret="x",
        readonly=True,
    )
    session = MagicMock(spec=MountSession)
    with (
        patch("dislocker_ui.elevate.needs_elevation", return_value=False),
        patch("dislocker_ui.runner._mount_in_process", return_value=session) as inproc,
        patch("dislocker_ui.elevate.run_elevated_mount") as elev,
    ):
        result = mount_volume(req, _deps(), lambda _m: None)
    assert result is session
    inproc.assert_called_once()
    elev.assert_not_called()


def test_elevated_fuse_setup_uses_canonical_staging_path() -> None:
    """The elevated pipeline delegates FUSE staging to the shared policy."""
    req = MountRequest(
        volume="/dev/disk2s1",
        method=UnlockMethod.USER_PASSWORD,
        secret="x",
        readonly=True,
    )
    session_path = Path("/var/db/dislocker-ui/501/active_session.json")
    fuse_path = Path("/var/db/dislocker-ui/staging/501/session-test")
    with patch(
        "dislocker_ui.runner.allocate_privileged_fuse_path", return_value=fuse_path
    ) as allocate:
        assert (
            _prepare_fuse_mount(req, elevated=True, session_path=session_path, uid=501) == fuse_path
        )
    allocate.assert_called_once_with(session_path, 501)


def test_elevated_fuse_setup_requires_canonical_state() -> None:
    """The root path never falls back to a regular temporary directory."""
    req = MountRequest(
        volume="/dev/disk2s1",
        method=UnlockMethod.USER_PASSWORD,
        secret="x",
        readonly=True,
    )
    with pytest.raises(RunnerError, match="canonical session state"):
        _prepare_fuse_mount(req, elevated=True, session_path=None, uid=501)


def test_fuse_popen_output_and_diagnostic_paths_follow_elevation_mode() -> None:
    """Elevated FUSE output uses the validated root log, never a user pipe."""
    handle = MagicMock()
    elevated = _fuse_popen_kwargs(True, handle)
    standard = _fuse_popen_kwargs(False, handle)
    session_path = Path("/var/db/dislocker-ui/501/active_session.json")
    assert elevated["stdout"] is handle
    assert elevated["start_new_session"] is True
    assert standard["stdout"] is not handle
    assert standard["text"] is True
    assert standard["errors"] == "replace"
    assert _diagnostic_log_path(True, session_path) == session_path.parent / "operation.log"
    assert _diagnostic_log_path(False, session_path) is None


def test_unmount_reelevates_when_session_elevated() -> None:
    """Elevated sessions re-prompt via run_elevated_unmount."""
    session = MountSession(
        volume="/dev/disk2s1",
        fuse_mount=str(_TMP / "f"),
        dislocker_file=str(_TMP / "f" / "dislocker-file"),
        raw_disk="/dev/disk9",
        ntfs_mount="/Volumes/X",
        readonly=True,
        used_ntfs3g=True,
        elevated=True,
    )
    with (
        patch("dislocker_ui.runner.load_session", return_value=session),
        patch("dislocker_ui.elevate.needs_elevation", return_value=True),
        patch(
            "dislocker_ui.elevate.elevation_transaction",
            _fake_elevation_transaction(_TMP / "s.json", _TMP / "l.log"),
        ),
        patch("dislocker_ui.elevate.run_elevated_unmount") as elev,
    ):
        unmount_volume(_deps(), lambda _m: None)
    elev.assert_called_once()


def test_bek_canonicalize_absolute_skips_expanduser(tmp_path: Path) -> None:
    """Absolute BEK paths are resolve()'d without expanduser."""
    bek = tmp_path / "key.bek"
    bek.write_bytes(b"x")
    req = MountRequest(
        volume="/dev/disk2s1",
        method=UnlockMethod.BEK_FILE,
        secret=str(bek),
        readonly=True,
    )
    with patch.object(Path, "expanduser", side_effect=AssertionError("no expanduser")):
        out = _canonicalize_bek_secret(req)
    assert out.secret == str(bek.resolve())


def test_bek_canonicalize_tilde_expands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Relative/tilde BEK paths expand in the parent path."""
    home = tmp_path / "home"
    home.mkdir()
    bek = home / "key.bek"
    bek.write_bytes(b"x")
    monkeypatch.setenv("HOME", str(home))
    req = MountRequest(
        volume="/dev/disk2s1",
        method=UnlockMethod.BEK_FILE,
        secret="~/key.bek",
        readonly=True,
    )
    out = _canonicalize_bek_secret(req)
    assert out.secret == str(bek.resolve())
    assert "~" not in out.secret


def test_daemonized_fuse_exit_keeps_waiting_for_the_file(tmp_path: Path) -> None:
    """dislocker-fuse exits 0 when it forks; the file may appear just after."""
    target = tmp_path / "dislocker-file"
    proc = MagicMock()
    calls = {"n": 0}

    def poll() -> int:
        calls["n"] += 1
        if calls["n"] == 2:
            target.touch()
        return 0

    proc.poll.side_effect = poll
    _wait_for_file(target, proc, lambda _m: None, timeout_s=5)
    assert target.exists()


def test_daemonized_fuse_without_file_times_out(tmp_path: Path) -> None:
    proc = MagicMock()
    proc.poll.return_value = 0
    with pytest.raises(RunnerError, match="Timed out"):
        _wait_for_file(tmp_path / "dislocker-file", proc, lambda _m: None, timeout_s=0.3)


def test_daemonized_fuse_failure_reports_buffered_error(tmp_path: Path) -> None:
    """A daemonized child's error is reported, with secrets redacted."""
    read_fd, write_fd = os.pipe()
    proc = MagicMock()
    proc.poll.return_value = 0  # the parent exited 0 after forking the daemon
    proc.stdout = os.fdopen(read_fd, "r")
    # Keep the write end open, as a live daemon would: a blocking read here
    # would hang instead of reporting the error. Close it after 2s so a
    # regression fails the test instead of stalling the suite.
    closed = threading.Event()

    def _close_later() -> None:
        if not closed.wait(2.0):
            os.close(write_fd)

    threading.Thread(target=_close_later, daemon=True).start()
    os.write(write_fd, b"fuse: bad mount point --user-password=top-secret\n")
    try:
        with pytest.raises(RunnerError, match="bad mount point") as info:
            _wait_for_file(
                tmp_path / "dislocker-file",
                proc,
                lambda _m: None,
                timeout_s=0.1,
            )
        assert "top-secret" not in str(info.value)
        assert "--user-password=***" in str(info.value)
    finally:
        closed.set()
        with contextlib.suppress(OSError):
            os.close(write_fd)
        proc.stdout.close()


def test_cleanup_warns_when_volume_umount_fails(tmp_path: Path) -> None:
    """A failed cleanup umount is reported and nothing is detached under it."""
    ntfs = tmp_path / "mnt"
    ntfs.mkdir()
    logs: list[str] = []
    with patch(
        "dislocker_ui.runner.subprocess.run",
        return_value=MagicMock(returncode=1, stdout="", stderr="busy"),
    ) as run:
        _best_effort_cleanup(ntfs.parent / "fuse", ntfs, "/dev/disk9", logs.append)
    assert any("may still be mounted" in line and "Unmount it manually" in line for line in logs)
    assert any("in place" in line for line in logs)
    assert not any("detach" in call.args[0] for call in run.call_args_list)


def test_wait_for_file_drains_a_chatty_child(tmp_path: Path) -> None:
    """A child writing more than the pipe buffer still reaches the mount."""
    target = tmp_path / "dislocker-file"
    script = (
        "import pathlib, sys\n"
        "sys.stdout.write('x' * 300000)\n"
        "sys.stdout.flush()\n"
        f"pathlib.Path({str(target)!r}).touch()\n"
    )
    child = subprocess.Popen(
        [sys.executable, "-c", script],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        _wait_for_file(target, child, lambda _m: None, timeout_s=10)
    finally:
        child.kill()
        child.wait()
    assert target.exists()


def test_wait_for_file_tolerates_invalid_child_output(tmp_path: Path) -> None:
    """Invalid UTF-8 from the child does not kill the drain or the mount."""
    target = tmp_path / "dislocker-file"
    script = (
        "import pathlib, sys\n"
        # More than a pipe buffer of invalid bytes: a drain that dies on the
        # first decode error would let the child block here forever.
        "sys.stdout.buffer.write(b'\\xff' * 300000)\n"
        "sys.stdout.buffer.flush()\n"
        f"pathlib.Path({str(target)!r}).touch()\n"
    )
    child = subprocess.Popen(
        [sys.executable, "-c", script],
        **_fuse_popen_kwargs(False, None),
    )
    try:
        _wait_for_file(target, child, lambda _m: None, timeout_s=10)
    finally:
        child.kill()
        child.wait()
    assert target.exists()


def test_pipe_drain_keeps_only_the_tail() -> None:
    """Drained output is bounded, so a chatty child cannot grow it."""
    read_fd, write_fd = os.pipe()
    stream = os.fdopen(read_fd, "r")
    writer = os.fdopen(write_fd, "w")
    drain = _PipeDrain(stream)
    drain.start()
    for index in range(2000):
        writer.write(f"line {index:04d}\n")
    writer.close()
    try:
        tail = drain.tail()
    finally:
        stream.close()
    assert len(tail) <= _PipeDrain._TAIL_CHARS
    assert tail.endswith("line 1999")
