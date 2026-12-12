"""
Unit tests for filesystem probe and FAT/ExFAT mount helpers.

Overall purpose:
  Cover BitLocker-To-Go post-decrypt routing (NTFS vs FAT vs ExFAT) without
  requiring a real disk image or FUSE.

Requirements:
  pytest.
"""

from __future__ import annotations

import plistlib
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from dislocker_ui.fat_mount import mount_fat
from dislocker_ui.fs_probe import classify_device, resolve_mount_filesystem
from dislocker_ui.runner import MountRequest, RunnerError, UnlockMethod


def _plist(data: dict) -> bytes:
    """Serialize *data* to a plist bytes blob for mocked diskutil output."""
    return plistlib.dumps(data)


def test_classify_device_fat32() -> None:
    """Classify msdos when diskutil reports MS-DOS FAT32."""
    info = {
        "FilesystemType": "msdos",
        "FilesystemName": "MS-DOS FAT32",
        "Content": "None",
    }
    with patch("dislocker_ui.fs_probe._diskutil_info", return_value=info):
        assert classify_device("/usr/sbin/diskutil", "/dev/disk4") == "msdos"


def test_classify_device_windows_fat_content() -> None:
    """Classify msdos from Content=Windows_FAT_32 (generic fat hint)."""
    info = {"Content": "Windows_FAT_32"}
    with patch("dislocker_ui.fs_probe._diskutil_info", return_value=info):
        assert classify_device("/usr/sbin/diskutil", "/dev/disk4") == "msdos"


def test_classify_device_ntfs() -> None:
    """Classify ntfs when diskutil reports an NTFS filesystem."""
    info = {"FilesystemType": "ntfs", "FilesystemName": "NTFS"}
    with patch("dislocker_ui.fs_probe._diskutil_info", return_value=info):
        assert classify_device("/usr/sbin/diskutil", "/dev/disk4") == "ntfs"


def test_classify_device_exfat() -> None:
    """Classify exfat when diskutil reports ExFAT."""
    info = {"FilesystemName": "ExFAT", "FilesystemType": "exfat"}
    with patch("dislocker_ui.fs_probe._diskutil_info", return_value=info):
        assert classify_device("/usr/sbin/diskutil", "/dev/disk4") == "exfat"


def test_resolve_falls_back_to_partition() -> None:
    """Whole-disk node with no FS → use first classified partition."""

    def fake_info(_diskutil: str, device: str) -> dict:
        """Return mocked diskutil info keyed by device path."""
        if device == "/dev/disk4":
            return {}
        if device == "/dev/disk4s1":
            return {"FilesystemType": "msdos", "FilesystemName": "MS-DOS FAT32"}
        return {}

    list_plist = _plist(
        {
            "AllDisksAndPartitions": [
                {
                    "DeviceIdentifier": "disk4",
                    "Partitions": [{"DeviceIdentifier": "disk4s1"}],
                }
            ]
        }
    )
    with (
        patch("dislocker_ui.fs_probe._diskutil_info", side_effect=fake_info),
        patch(
            "dislocker_ui.fs_probe.subprocess.run",
            return_value=MagicMock(returncode=0, stdout=list_plist),
        ),
    ):
        device, kind = resolve_mount_filesystem("/usr/sbin/diskutil", "/dev/disk4")
    assert device == "/dev/disk4s1"
    assert kind == "msdos"


def test_resolve_unknown_raises() -> None:
    """Raise when neither the whole disk nor partitions classify."""
    with (
        patch("dislocker_ui.fs_probe._diskutil_info", return_value={}),
        patch(
            "dislocker_ui.fs_probe.subprocess.run",
            return_value=MagicMock(returncode=1, stdout=b""),
        ),
        pytest.raises(RuntimeError, match="Could not detect"),
    ):
        resolve_mount_filesystem("/usr/sbin/diskutil", "/dev/disk9")


def test_mount_fat_invokes_mount_msdos(tmp_path: Path) -> None:
    """_mount_fat invokes mount_msdos with uid/gid and owner-only mode 700."""
    req = MountRequest(
        volume="/dev/disk2s1",
        method=UnlockMethod.USER_PASSWORD,
        secret="secret",
        readonly=True,
        volume_label="CMR",
    )
    mountpoint = tmp_path / "mnt"
    log = MagicMock()
    with patch("dislocker_ui.runner._run") as run:
        used = mount_fat(req, "/dev/disk999", mountpoint, log, kind="msdos", uid=501, gid=20)

    assert used is False
    cmd = run.call_args.args[0]
    assert cmd[0] == "/sbin/mount_msdos"
    assert cmd[1:7] == ["-u", "501", "-g", "20", "-m", "700"]
    assert cmd[7:9] == ["-o", "rdonly"]
    assert cmd[9:] == ["/dev/disk999", str(mountpoint)]


def test_mount_decrypted_volume_routes_fat() -> None:
    """Runner probes the attached image and dispatches to mount_fat for msdos."""
    from dislocker_ui.deps import DepsStatus
    from dislocker_ui.runner import _mount_decrypted_volume

    deps = DepsStatus(
        dislocker_fuse="/bin/dislocker-fuse",
        hdiutil="/bin/hdiutil",
        diskutil="/bin/diskutil",
        umount="/bin/umount",
        ntfs3g="/bin/ntfs-3g",
    )
    req = MountRequest(
        volume="/dev/disk2s1",
        method=UnlockMethod.USER_PASSWORD,
        secret="secret",
        readonly=True,
        volume_label="CMR",
    )
    logs: list[str] = []
    with (
        patch(
            "dislocker_ui.runner.resolve_mount_filesystem",
            return_value=("/dev/disk4", "msdos"),
        ),
        patch("dislocker_ui.runner._mount_fat", return_value=False) as fat,
        patch("dislocker_ui.runner._mount_ntfs") as ntfs,
    ):
        used = _mount_decrypted_volume(
            deps, req, "/dev/disk4", Path("/Volumes/CMR"), logs.append, uid=501, gid=20
        )
    assert used is False
    fat.assert_called_once()
    ntfs.assert_not_called()
    assert any("msdos" in line for line in logs)


def test_mount_fat_exfat_rw_omits_rdonly(tmp_path: Path) -> None:
    """ExFAT read/write mounts omit the rdonly option."""
    req = MountRequest(
        volume="/dev/disk2s1",
        method=UnlockMethod.USER_PASSWORD,
        secret="secret",
        readonly=False,
        volume_label="X",
    )
    mountpoint = tmp_path / "mnt"
    with patch("dislocker_ui.runner._run") as run:
        mount_fat(req, "/dev/disk8", mountpoint, lambda _m: None, kind="exfat", uid=501, gid=20)
    cmd = run.call_args.args[0]
    assert cmd[0] == "/sbin/mount_exfat"
    assert "-o" not in cmd
    assert "rdonly" not in cmd


def test_mount_ntfs_without_ntfs3g_raises() -> None:
    """NTFS routing fails clearly when ntfs-3g is absent."""
    from dislocker_ui.deps import DepsStatus
    from dislocker_ui.runner import _mount_decrypted_volume

    deps = DepsStatus(
        dislocker_fuse="/bin/dislocker-fuse",
        hdiutil="/bin/hdiutil",
        diskutil="/bin/diskutil",
        umount="/bin/umount",
        ntfs3g=None,
    )
    req = MountRequest(
        volume="/dev/disk2s1",
        method=UnlockMethod.USER_PASSWORD,
        secret="secret",
        readonly=True,
        volume_label="WIN",
    )
    with (
        patch(
            "dislocker_ui.runner.resolve_mount_filesystem",
            return_value=("/dev/disk4", "ntfs"),
        ),
        pytest.raises(RunnerError, match="requires ntfs-3g"),
    ):
        _mount_decrypted_volume(
            deps, req, "/dev/disk4", Path("/Volumes/WIN"), lambda _m: None, uid=501, gid=20
        )


def test_mount_fat_rejects_unknown_kind(tmp_path: Path) -> None:
    """Reject unsupported filesystem kinds before invoking mount helpers."""
    req = MountRequest(
        volume="/dev/disk2s1",
        method=UnlockMethod.USER_PASSWORD,
        secret="x",
        readonly=True,
        volume_label="Y",
    )
    with pytest.raises(RunnerError, match="Unsupported"):
        mount_fat(req, "/dev/disk1", tmp_path / "m", lambda _m: None, kind="zfs")


def test_mount_fat_rejects_non_physical_disk(tmp_path: Path) -> None:
    """Reject disk paths that are not physical /dev/diskN[sM] selectors."""
    req = MountRequest(
        volume="/dev/disk2s1",
        method=UnlockMethod.USER_PASSWORD,
        secret="x",
        readonly=True,
        volume_label="Y",
    )
    with pytest.raises(RunnerError, match="non-physical"):
        mount_fat(
            req,
            "/dev/disk4; rm -rf /",
            tmp_path / "m",
            lambda _m: None,
            kind="msdos",
            uid=501,
            gid=20,
        )


def test_mount_fat_rejects_unsafe_mountpoint() -> None:
    """Reject mountpoints with shell-metacharacter path segments."""
    req = MountRequest(
        volume="/dev/disk2s1",
        method=UnlockMethod.USER_PASSWORD,
        secret="x",
        readonly=True,
        volume_label="Y",
    )
    with pytest.raises(RunnerError, match="unsafe characters"):
        mount_fat(
            req,
            "/dev/disk1",
            Path("/Volumes/bad;id"),
            lambda _m: None,
            kind="msdos",
            uid=501,
            gid=20,
        )


def _fat_req(readonly: bool) -> MountRequest:
    return MountRequest(
        volume="/dev/disk2s1",
        method=UnlockMethod.USER_PASSWORD,
        secret="secret",
        readonly=readonly,
        volume_label="CMR",
    )


def test_mount_fat_falls_back_to_diskutil_when_kext_missing(tmp_path: Path) -> None:
    """FSKit-only macOS: mount_msdos cannot load its kext, so diskutil mounts."""
    from dislocker_ui.runner import RunnerError

    mountpoint = tmp_path / "mnt"
    mountpoint.mkdir()
    mountpoint.chmod(0o700)
    req = _fat_req(True)
    errors = [RunnerError("mount_msdos: msdos filesystem is not available"), None]

    def run(cmd: list[str], _log: object) -> None:
        err = errors.pop(0)
        if err:
            raise err

    with patch("dislocker_ui.runner._run", side_effect=run) as mock:
        mount_fat(
            req,
            "/dev/disk7",
            mountpoint,
            lambda _m: None,
            kind="msdos",
            uid=501,
            gid=20,
        )
    # FSKit ignores the helper's -u/-g/-m: ownership and owner-only mode must
    # survive into the fallback or the volume mounts with default access.
    assert mock.call_args.args[0] == [
        "/usr/sbin/diskutil",
        "mount",
        "readOnly",
        "-mountOptions",
        "uid=501,gid=20,mask=700",
        "-mountPoint",
        str(mountpoint),
        "/dev/disk7",
    ]


def test_mount_fat_diskutil_fallback_rw_omits_readonly(tmp_path: Path) -> None:
    """The read/write fallback keeps ownership but does not pass readOnly."""
    from dislocker_ui.runner import RunnerError

    calls: list[list[str]] = []
    mountpoint = tmp_path / "m"
    mountpoint.mkdir()
    mountpoint.chmod(0o700)

    def run(cmd: list[str], _log: object) -> None:
        calls.append(cmd)
        if len(calls) == 1:
            raise RunnerError("mount_exfat: exfat filesystem is not available")

    with patch("dislocker_ui.runner._run", side_effect=run):
        mount_fat(
            _fat_req(False),
            "/dev/disk7",
            mountpoint,
            lambda _m: None,
            kind="exfat",
            uid=501,
            gid=20,
        )
    assert len(calls) == 2
    assert calls[1] == [
        "/usr/sbin/diskutil",
        "mount",
        "-mountOptions",
        "uid=501,gid=20,mask=700",
        "-mountPoint",
        str(mountpoint),
        "/dev/disk7",
    ]


def test_mount_fat_other_errors_are_not_retried(tmp_path: Path) -> None:
    from dislocker_ui.runner import RunnerError

    req = _fat_req(True)
    mountpoint = tmp_path / "m"
    with (
        patch("dislocker_ui.runner._run", side_effect=RunnerError("Device busy")) as run,
        pytest.raises(RunnerError, match="busy"),
    ):
        mount_fat(req, "/dev/disk7", mountpoint, lambda _m: None, kind="msdos")
    assert run.call_count == 1


@pytest.mark.parametrize("mode", [0o700, 0o500])
def test_mount_fat_diskutil_fallback_accepts_owner_only(tmp_path: Path, mode: int) -> None:
    """An owner-only fallback mount is allowed."""
    from dislocker_ui.runner import RunnerError

    mountpoint = tmp_path / "m"
    mountpoint.mkdir()
    mountpoint.chmod(mode)
    req = _fat_req(True)
    errors = [RunnerError("mount_msdos: msdos filesystem is not available"), None]

    def run(_cmd: list[str], _log: object) -> None:
        err = errors.pop(0)
        if err:
            raise err

    with patch("dislocker_ui.runner._run", side_effect=run):
        mount_fat(
            req,
            "/dev/disk7",
            mountpoint,
            lambda _m: None,
            kind="msdos",
            uid=501,
            gid=20,
        )


def test_mount_fat_diskutil_fallback_rejects_shared_access(tmp_path: Path) -> None:
    """A shared-access fallback is unmounted before the mount is refused."""
    from dislocker_ui.runner import RunnerError

    mountpoint = tmp_path / "m"
    mountpoint.mkdir()
    mountpoint.chmod(0o755)
    calls: list[list[str]] = []
    req = _fat_req(True)

    def run(cmd: list[str], _log: object, **_kwargs: object) -> None:
        calls.append(list(cmd))
        if cmd[0] == "/sbin/mount_msdos":
            raise RunnerError("mount_msdos: msdos filesystem is not available")

    with (
        patch("dislocker_ui.runner._run", side_effect=run),
        # Still mounted after the plain unmount; the forced one clears it.
        patch("dislocker_ui.fat_mount._is_mounted", side_effect=[True, False]),
        pytest.raises(RunnerError, match="refused and unmounted"),
    ):
        mount_fat(
            req,
            "/dev/disk7",
            mountpoint,
            lambda _m: None,
            kind="msdos",
            uid=501,
            gid=20,
        )
    assert calls[-2:] == [
        ["/usr/sbin/diskutil", "unmount", str(mountpoint)],
        ["/usr/sbin/diskutil", "unmount", "force", str(mountpoint)],
    ]


def test_mount_fat_refusal_skips_force_when_plain_unmount_works(tmp_path: Path) -> None:
    """A successful plain unmount is not escalated to a forced one."""
    from dislocker_ui.runner import RunnerError

    mountpoint = tmp_path / "m"
    mountpoint.mkdir()
    mountpoint.chmod(0o755)
    calls: list[list[str]] = []
    req = _fat_req(True)

    def run(cmd: list[str], _log: object, **_kwargs: object) -> None:
        calls.append(list(cmd))
        if cmd[0] == "/sbin/mount_msdos":
            raise RunnerError("mount_msdos: msdos filesystem is not available")

    with (
        patch("dislocker_ui.runner._run", side_effect=run),
        patch("dislocker_ui.fat_mount._is_mounted", return_value=False),
        pytest.raises(RunnerError, match="refused and unmounted"),
    ):
        mount_fat(
            req,
            "/dev/disk7",
            mountpoint,
            lambda _m: None,
            kind="msdos",
            uid=501,
            gid=20,
        )
    assert calls[-1] == ["/usr/sbin/diskutil", "unmount", str(mountpoint)]
    assert not any("force" in cmd for cmd in calls)


def test_mount_fat_refusal_rechecks_state_after_a_failed_unmount(tmp_path: Path) -> None:
    """A timed-out unmount is followed by a mount-table check, not a blind force."""
    from dislocker_ui.runner import RunnerError

    mountpoint = tmp_path / "m"
    mountpoint.mkdir()
    mountpoint.chmod(0o755)
    calls: list[list[str]] = []
    logs: list[str] = []
    req = _fat_req(True)

    def run(cmd: list[str], _log: object, **_kwargs: object) -> None:
        calls.append(list(cmd))
        if cmd[0] == "/sbin/mount_msdos":
            raise RunnerError("mount_msdos: msdos filesystem is not available")
        if cmd[1:2] == ["mount"]:
            return
        raise RunnerError("Command timed out after 10 seconds: /usr/sbin/diskutil")

    with (
        patch("dislocker_ui.runner._run", side_effect=run),
        # The unmount call hung, but the volume is gone: no forced retry.
        patch("dislocker_ui.fat_mount._is_mounted", return_value=False),
        pytest.raises(RunnerError, match="refused and unmounted"),
    ):
        mount_fat(req, "/dev/disk7", mountpoint, logs.append, kind="msdos", uid=501, gid=20)
    assert not any("force" in cmd for cmd in calls)
    assert any("plain unmount of the refused volume failed" in line for line in logs)


def test_mount_fat_refusal_reports_a_volume_that_stays_mounted(tmp_path: Path) -> None:
    """When neither unmount clears it, the error says it may still be mounted."""
    from dislocker_ui.runner import RunnerError

    mountpoint = tmp_path / "m"
    mountpoint.mkdir()
    mountpoint.chmod(0o755)
    req = _fat_req(True)

    def run(cmd: list[str], _log: object, **_kwargs: object) -> None:
        if cmd[0] == "/sbin/mount_msdos":
            raise RunnerError("mount_msdos: msdos filesystem is not available")

    with (
        patch("dislocker_ui.runner._run", side_effect=run),
        patch("dislocker_ui.fat_mount._is_mounted", return_value=True),
        pytest.raises(RunnerError, match="may still be mounted; unmount it manually"),
    ):
        mount_fat(
            req,
            "/dev/disk7",
            mountpoint,
            lambda _m: None,
            kind="msdos",
            uid=501,
            gid=20,
        )
