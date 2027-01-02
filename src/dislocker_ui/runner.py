"""
Mount/unmount orchestration for dislocker-ui.

Overall purpose:
  Drive the macOS sequence: dislocker-fuse → hdiutil attach → filesystem
  mount (ntfs-3g for NTFS; mount_msdos / mount_exfat for FAT/ExFAT), and the
  reverse for Unmount. Commands are logged via a callback; secrets are never
  written to the log.

Inputs:
  MountRequest (volume, unlock method, credentials, readonly).
  DepsStatus (provided by the caller; privileged discovery is used when
  running as root).

Outputs:
  MountSession on success; raised RunnerError on failure.
  Side effects: FUSE mount under the process temp dir (not world-writable
  /tmp), raw disk attach, /Volumes mount, session file.

Requirements:
  dislocker-fuse, hdiutil, umount; ntfs-3g for NTFS volumes; system
  mount_msdos / mount_exfat for FAT/ExFAT BitLocker To Go volumes.
"""

from __future__ import annotations

import io
import os
import re
import shutil
import stat
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path
from typing import cast

from dislocker_ui.deps import DepsStatus
from dislocker_ui.fat_mount import mount_fat as _mount_fat
from dislocker_ui.fs_probe import resolve_mount_filesystem
from dislocker_ui.mount_policy import (
    VOLUMES_ROOT,
    allocate_privileged_fuse_path,
    elevated_request_error,
    is_safe_volume_label,
    session_paths_error,
)
from dislocker_ui.ntfs_mount import assert_mount_owner as _assert_mount_owner
from dislocker_ui.ntfs_mount import mount_ntfs as _mount_ntfs
from dislocker_ui.recovery_key import RecoveryKeyError, normalize_recovery_password
from dislocker_ui.redact import redact_secrets
from dislocker_ui.session import (
    MountSession,
    active_session_path_for_user,
    clear_session,
    legacy_session_present,
    legacy_session_recovery_message,
    load_session,
    manual_session_cleanup_hint,
    save_session,
    session_owner_mismatch,
)
from dislocker_ui.unmount_steps import (
    HDIUTIL,
    RunnerError,
    _attached_disk_images,
    _clear_stale_session,
    _detach_raw_disk,
    _expected_image_path,
    _is_mounted,
    _normalized_hdiutil_image_path,
    _remove_empty_ntfs_dir,
    _remove_fuse_dir,
    _unmount_fuse,
    _unmount_ntfs,
    session_targets_gone,
)
from dislocker_ui.unmount_steps import _run as _run

LogFn = Callable[[str], None]


class UnlockMethod(StrEnum):
    """How BitLocker keys are unlocked."""

    USER_PASSWORD = "user_password"
    RECOVERY_PASSWORD = "recovery_password"
    BEK_FILE = "bek_file"


@dataclass
class MountRequest:
    """User choices for a Mount operation."""

    volume: str
    method: UnlockMethod
    secret: str
    readonly: bool
    volume_label: str = "DislockerUI"


def mount_volume(
    req: MountRequest,
    deps: DepsStatus,
    log: LogFn,
    *,
    session_path: Path | None = None,
    uid: int | None = None,
    gid: int | None = None,
    elevated: bool = False,
    fuse_log_handle: object | None = None,
) -> MountSession:
    """
    Unlock and mount a BitLocker volume for Finder access.

    Public facade: on Darwin when not root, dispatches through elevate.py.
    Privileged child calls this with elevated=True and euid==0 (no re-entry).
    """
    from dislocker_ui.elevate import elevation_transaction, needs_elevation, run_elevated_mount

    # Normalize before the admin prompt; the child re-checks (idempotent).
    req = _normalize_recovery_secret(req)

    if not elevated and needs_elevation():
        # Reject an already-active session here, before prompting for admin
        # credentials — the child would reject it anyway (exit 3).
        canonical_path = session_path or active_session_path_for_user()
        existing = load_session(canonical_path)
        # Advisory only: a stale-looking session does not block here (and is
        # never cleared — the root child decides authoritatively). A wrong
        # "stale" guess costs one admin prompt at most. This relies on the
        # explicit lstat gate: an unprivileged lstat inside the root-0700
        # staging dir fails, so elevated sessions validate as invalid →
        # not stale, keep blocking here, and fall through to Unmount.
        if existing is not None and not session_targets_gone(
            existing, deps.hdiutil or HDIUTIL, canonical_path
        ):
            raise RunnerError(
                "A session is already active. Click Unmount before mounting again.\n"
                f"NTFS mount: {existing.ntfs_mount}"
            )
        # Legacy records deliberately live only in the old user-owned location.
        if legacy_session_present():
            raise RunnerError(legacy_session_recovery_message())
        # Hold the per-user lock across prepare + osascript so a concurrent
        # elevation cannot sweep this transaction's request/log files.
        with elevation_transaction() as (sess_path, log_path):
            target = session_path or sess_path
            return run_elevated_mount(
                req,
                log,
                session_path=target,
                log_path=log_path,
            )

    return _mount_in_process(
        req,
        deps,
        log,
        session_path=session_path,
        uid=uid,
        gid=gid,
        elevated=elevated,
        fuse_log_handle=fuse_log_handle,
    )


def _mount_in_process(
    req: MountRequest,
    deps: DepsStatus,
    log: LogFn,
    *,
    session_path: Path | None = None,
    uid: int | None = None,
    gid: int | None = None,
    elevated: bool = False,
    fuse_log_handle: object | None = None,
) -> MountSession:
    """In-process mount pipeline (root / already elevated / non-Darwin)."""
    req = _canonicalize_bek_secret(_normalize_recovery_secret(req))
    volume = _validate_mount_request(req, deps, log, session_path=session_path)
    fuse_mount = _prepare_fuse_mount(req, elevated=elevated, session_path=session_path, uid=uid)
    ntfs_mount = _allocate_volume_path(req.volume_label)
    fuse_proc: subprocess.Popen[str] | None = None
    raw_disk: str | None = None
    try:
        cmd = _build_dislocker_cmd(deps, req, fuse_mount)
        log("Starting dislocker-fuse…")
        log(_redact_cmd(cmd))
        fuse_proc = subprocess.Popen(cmd, **_fuse_popen_kwargs(elevated, fuse_log_handle))

        dislocker_file = fuse_mount / "dislocker-file"
        _wait_for_file(
            dislocker_file,
            fuse_proc,
            log,
            timeout_s=45,
            diagnostic_log_path=_diagnostic_log_path(elevated, session_path),
        )

        log("Attaching raw filesystem image with hdiutil…")
        raw_disk = _hdiutil_attach(deps, dislocker_file, log)
        log(f"Attached as {raw_disk}")

        used_ntfs3g = _mount_decrypted_volume(
            deps, req, raw_disk, ntfs_mount, log, uid=uid, gid=gid
        )
        _assert_mount_owner(ntfs_mount, uid=uid, gid=gid, log=log)
        session = MountSession(
            volume=volume,
            fuse_mount=str(fuse_mount),
            dislocker_file=str(dislocker_file),
            raw_disk=raw_disk,
            ntfs_mount=str(ntfs_mount),
            readonly=req.readonly,
            used_ntfs3g=used_ntfs3g,
            elevated=elevated,
        )
        save_session(session, session_path, owner_gid=gid if elevated else None)
        log(f"Mounted successfully at {ntfs_mount}")
        return session

    except Exception:
        log("Mount failed — attempting cleanup…")
        _best_effort_cleanup(
            fuse_mount,
            ntfs_mount,
            raw_disk=raw_disk,
            log=log,
            session_path=session_path,
        )
        if fuse_proc is not None and fuse_proc.poll() is None:
            fuse_proc.terminate()
        raise


def _prepare_fuse_mount(
    req: MountRequest, *, elevated: bool, session_path: Path | None, uid: int | None
) -> Path:
    """Allocate the FUSE directory under the applicable trust boundary."""
    if not elevated:
        return Path(tempfile.mkdtemp(prefix="dislocker-ui-"))
    _validate_elevated_request(req)
    if session_path is None or uid is None:
        raise RunnerError("privileged mount requires canonical session state")
    try:
        return allocate_privileged_fuse_path(session_path, uid)
    except RuntimeError as exc:
        raise RunnerError(str(exc)) from exc


def _fuse_popen_kwargs(elevated: bool, fuse_log_handle: object | None) -> dict[str, object]:
    """Return safe process-output settings for the current mount mode."""
    if elevated and fuse_log_handle is not None:
        # The root helper owns and has already validated this open handle.
        return {
            "stdout": fuse_log_handle,
            "stderr": subprocess.STDOUT,
            "start_new_session": True,
        }
    return {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.STDOUT,
        "text": True,
        # A damaged child can emit invalid UTF-8; keep draining with
        # replacement characters instead of killing the reader thread.
        "errors": "replace",
    }


def _diagnostic_log_path(elevated: bool, session_path: Path | None) -> Path | None:
    """Return the canonical root diagnostic path when one is available."""
    if elevated and session_path is not None:
        return session_path.parent / "operation.log"
    return None


def unmount_volume(
    deps: DepsStatus,
    log: LogFn,
    *,
    session_path: Path | None = None,
) -> None:
    """
    Reverse the last MountSession: umount NTFS, detach raw disk, umount FUSE.

    When the session was created via elevation and we are not root, re-elevate
    (second admin prompt — accepted for 0.2.0).
    """
    from dislocker_ui.elevate import elevation_transaction, needs_elevation, run_elevated_unmount

    canonical_path = (
        (session_path or active_session_path_for_user()) if needs_elevation() else session_path
    )
    # A root-owned session file must actually be owned by root; the
    # unprivileged GUI status read keeps working without the check.
    require_owner: int | None = 0 if os.geteuid() == 0 else None
    session = load_session(canonical_path, require_owner=require_owner)
    if session is None:
        raise _missing_session_error(canonical_path, require_owner)

    if session.elevated and needs_elevation():
        with elevation_transaction() as (_sess_path, log_path):
            run_elevated_unmount(log, log_path=log_path)
        return

    error = session_paths_error(session, canonical_path)
    if error:
        raise RunnerError(f"{error}. {manual_session_cleanup_hint(canonical_path)}")
    errors: list[str] = []
    images = _attached_disk_images(deps.hdiutil or HDIUTIL)
    errors.extend(_unmount_ntfs(deps, session, log, session_path=canonical_path, images=images))
    if errors:
        # The volume may still be mounted (unverified, foreign, or busy):
        # never detach its image or unmount the FUSE layer underneath it.
        raise RunnerError("Unmount incomplete; state was retained for retry:\n" + "\n".join(errors))
    errors.extend(_detach_raw_disk(deps, session, log, session_path=canonical_path, images=images))
    errors.extend(_unmount_fuse(deps, session, log, session_path=canonical_path))
    if not errors:
        errors.extend(
            _remove_fuse_dir(
                session.fuse_mount, elevated=session.elevated, session_path=canonical_path
            )
        )
        errors.extend(_remove_empty_ntfs_dir(session.ntfs_mount, log))
    if not errors:
        clear_session(canonical_path)
    if errors:
        raise RunnerError("Unmount incomplete; state was retained for retry:\n" + "\n".join(errors))
    else:
        log("Unmounted successfully")


def _missing_session_error(canonical_path: Path | None, require_owner: int | None) -> RunnerError:
    """Explain why no trusted session could be loaded for unmount."""
    if require_owner is not None and session_owner_mismatch(canonical_path, require_owner):
        return RunnerError(
            "Session file is not owned by root and cannot be trusted. "
            + manual_session_cleanup_hint(canonical_path)
        )
    # Probe the old user-owned path, never the trusted canonical state path.
    if legacy_session_present():
        return RunnerError(legacy_session_recovery_message())
    return RunnerError("No active session found to unmount")


def _canonicalize_bek_secret(req: MountRequest) -> MountRequest:
    """
    Resolve BEK paths before use.

    Absolute paths (elevated child) are used as-is via resolve() without
    expanduser, so root does not reinterpret ``~``. Relative/tilde paths are
    expanded only in the unprivileged parent path.
    """
    if req.method != UnlockMethod.BEK_FILE:
        return req
    path = Path(req.secret)
    resolved = str(path.resolve()) if path.is_absolute() else str(path.expanduser().resolve())
    return MountRequest(
        volume=req.volume,
        method=req.method,
        secret=resolved,
        readonly=req.readonly,
        volume_label=req.volume_label,
    )


def _normalize_recovery_secret(req: MountRequest) -> MountRequest:
    """Accept a recovery password with or without dashes; reject typos early."""
    if req.method != UnlockMethod.RECOVERY_PASSWORD:
        return req
    try:
        return cast(MountRequest, replace(req, secret=normalize_recovery_password(req.secret)))
    except RecoveryKeyError as exc:
        raise RunnerError(str(exc)) from exc


def _validate_mount_request(
    req: MountRequest,
    deps: DepsStatus,
    log: LogFn,
    *,
    session_path: Path | None = None,
) -> str:
    """Validate mount inputs; return the stripped volume path."""
    if not deps.core_ok:
        missing = ", ".join(deps.missing_core())
        raise RunnerError(f"Missing required tools: {missing}")

    volume = req.volume.strip()
    if not volume:
        raise RunnerError("Volume path is empty")
    if not Path(volume).exists():
        raise RunnerError(f"Volume path does not exist: {volume}")

    if req.method == UnlockMethod.BEK_FILE:
        bek = Path(req.secret)
        if not bek.is_file():
            raise RunnerError(f"BEK file not found: {bek}")
    elif not req.secret:
        raise RunnerError("Password / recovery password is empty")

    require_owner: int | None = 0 if os.geteuid() == 0 else None
    existing = load_session(session_path, require_owner=require_owner)
    if (
        existing is None
        and require_owner is not None
        and session_owner_mismatch(session_path, require_owner)
    ):
        # A distrusted file must block mounting, not silently orphan live
        # mounts behind it: the operator removes it by hand (see hint).
        raise RunnerError(
            "Session file is not owned by root and cannot be trusted. "
            + manual_session_cleanup_hint(session_path)
        )
    if existing is not None and not _clear_stale_session(
        existing, session_path, deps.hdiutil or HDIUTIL, log
    ):
        raise RunnerError(
            "A session is already active. Click Unmount before mounting again.\n"
            f"NTFS mount: {existing.ntfs_mount}"
        )
    return volume


def _mount_decrypted_volume(
    deps: DepsStatus,
    req: MountRequest,
    raw_disk: str,
    mountpoint: Path,
    log: LogFn,
    *,
    uid: int | None,
    gid: int | None,
) -> bool:
    """Probe the attached image and mount via ntfs-3g or mount_msdos/exfat."""
    diskutil = deps.diskutil or "/usr/sbin/diskutil"
    try:
        device, kind = resolve_mount_filesystem(diskutil, raw_disk)
    except RuntimeError as exc:
        raise RunnerError(str(exc)) from exc
    if device != raw_disk:
        log(f"Using partition {device} ({kind}) on attached image {raw_disk}")
    else:
        log(f"Detected {kind} on {device}")
    if kind == "ntfs":
        if not deps.ntfs3g:
            raise RunnerError(
                "NTFS volume requires ntfs-3g (not found). "
                "FAT/ExFAT BitLocker To Go volumes do not need it."
            )
        return _mount_ntfs(deps, req, device, mountpoint, log, uid=uid, gid=gid)
    return _mount_fat(req, device, mountpoint, log, kind=kind, uid=uid, gid=gid)


def _build_dislocker_cmd(
    deps: DepsStatus,
    req: MountRequest,
    fuse_mount: Path,
) -> list[str]:
    """Assemble the dislocker-fuse argv (includes secret; do not log raw)."""
    assert deps.dislocker_fuse
    # -v = ERROR level, so key errors show; -vvvv (DEBUG) prints the password.
    cmd = [deps.dislocker_fuse, "-v", "-V", req.volume]
    if req.readonly:
        cmd.append("-r")

    if req.method == UnlockMethod.USER_PASSWORD:
        cmd.append(f"--user-password={req.secret}")
    elif req.method == UnlockMethod.RECOVERY_PASSWORD:
        cmd.append(f"--recovery-password={req.secret}")
    elif req.method == UnlockMethod.BEK_FILE:
        # Parent/elevate canonicalize; do not expanduser here (root would expand ~ wrongly).
        cmd.extend(["--bekfile", str(Path(req.secret))])
    else:
        raise RunnerError(f"Unsupported unlock method: {req.method}")

    cmd.extend(["--", str(fuse_mount)])
    return cmd


def _redact_cmd(cmd: list[str]) -> str:
    """Return a shell-ish string safe for logs (passwords redacted)."""
    redacted: list[str] = []
    for part in cmd:
        if part.startswith("--user-password="):
            redacted.append("--user-password=***")
        elif part.startswith("--recovery-password="):
            redacted.append("--recovery-password=***")
        else:
            redacted.append(part)
    return " ".join(redacted)


def _wait_for_file(
    path: Path,
    proc: subprocess.Popen[str],
    log: LogFn,
    timeout_s: float,
    *,
    diagnostic_log_path: Path | None = None,
) -> None:
    """Wait until dislocker-file exists or the fuse process exits."""
    # Drain stdout for the child's whole startup: with ERROR verbosity a
    # failing or damaged volume can fill the pipe buffer, which would block the
    # child before it ever creates dislocker-file. libfuse's daemonize redirects
    # stdout to /dev/null, so the drain ends there (or at exit/termination) and
    # only startup output is ever captured.
    drain = _PipeDrain(proc.stdout) if isinstance(proc.stdout, io.TextIOBase) else None
    if drain is not None:
        drain.start()
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if path.exists():
            log(f"Found {path}")
            return
        # Exit 0 means dislocker-fuse daemonized; macFUSE may still be
        # finishing the mount, so keep waiting for the file.
        if proc.poll() not in (None, 0):
            raise RunnerError(
                "dislocker-fuse exited before creating dislocker-file.\n"
                + _failure_detail(drain, diagnostic_log_path)
            )
        time.sleep(0.25)
    detail = _failure_detail(drain, diagnostic_log_path)
    raise RunnerError(f"Timed out waiting for {path}" + (f"\n{detail}" if detail else ""))


def _failure_detail(drain: _PipeDrain | None, diagnostic_log_path: Path | None) -> str:
    """Return the child's drained output, or where to find the root log."""
    detail = drain.tail() if drain is not None else ""
    if detail:
        # Defense in depth: ERROR-level output should never carry the secret,
        # but never hand unmasked child text to the log or an exception.
        return redact_secrets(detail)
    if diagnostic_log_path is not None:
        return f"See privileged diagnostic log: {diagnostic_log_path}"
    return ""


class _PipeDrain(threading.Thread):
    """Read a child's stdout continuously so the child never blocks on it.

    Runs until the pipe closes (fuse daemonize, exit, or termination) and
    keeps only the tail for diagnostics, so output cannot grow without bound.
    """

    _TAIL_CHARS = 8 * 1024

    def __init__(self, stream: io.TextIOBase) -> None:
        super().__init__(daemon=True, name="dislocker-output")
        self._stream = stream
        self._lock = threading.Lock()
        self._tail = ""

    def run(self) -> None:
        try:
            while line := self._stream.readline(4096):
                with self._lock:
                    self._tail = (self._tail + line)[-self._TAIL_CHARS :]
        except (OSError, ValueError):
            return

    def tail(self) -> str:
        """Return the retained tail, waiting briefly for the reader to finish."""
        self.join(timeout=0.2)
        with self._lock:
            return self._tail.strip()


def _hdiutil_attach(deps: DepsStatus, image: Path, log: LogFn) -> str:
    """Attach a raw disk image; return the /dev/diskN node."""
    assert deps.hdiutil
    proc = subprocess.run(
        [
            deps.hdiutil,
            "attach",
            "-imagekey",
            "diskimage-class=CRawDiskImage",
            "-nomount",
            str(image),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    log(proc.stdout.strip() or "(no hdiutil stdout)")
    if proc.returncode != 0:
        raise RunnerError(proc.stderr.strip() or "hdiutil attach failed")

    whole = re.findall(r"(/dev/disk\d+)\b", proc.stdout)
    if whole:
        return whole[0]
    parts = re.findall(r"(/dev/disk\d+s\d+)\b", proc.stdout)
    if parts:
        return parts[0]
    raise RunnerError("Could not parse disk device from hdiutil attach output")


def _allocate_volume_path(label: str) -> Path:
    """Create and return a new direct child of ``/Volumes`` for *label*."""
    _validate_volume_label(label)
    for i in range(2, 50):
        suffix = "" if i == 2 else f"-{i - 1}"
        candidate = VOLUMES_ROOT / f"{label}{suffix}"
        try:
            candidate.mkdir(mode=0o755)
            info = os.lstat(candidate)
            if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
                raise RunnerError("mountpoint creation escaped /Volumes")
            return candidate
        except FileExistsError:
            continue
    raise RunnerError("Could not allocate a free /Volumes mount point")


def _best_effort_cleanup(
    fuse_mount: Path,
    ntfs_mount: Path,
    raw_disk: str | None,
    log: LogFn,
    *,
    session_path: Path | None = None,
) -> None:
    """Attempt to undo partial mount state after a failure."""
    if _cleanup_volume(ntfs_mount, log):
        # Never detach the image or the FUSE layer under a live volume.
        log(f"Cleanup left {ntfs_mount} and its backing image in place; unmount it manually")
        return
    if raw_disk:
        _detach_attached_image(raw_disk, fuse_mount, log)
    if fuse_mount.exists():
        subprocess.run(["/sbin/umount", str(fuse_mount)], check=False, capture_output=True)
        shutil.rmtree(fuse_mount, ignore_errors=True)
    clear_session(session_path)
    log("Partial cleanup done")


def _cleanup_volume(ntfs_mount: Path, log: LogFn) -> bool:
    """Unmount the failed volume; return True when it is still mounted."""
    if not ntfs_mount.exists():
        return False
    result = subprocess.run(["/sbin/umount", str(ntfs_mount)], check=False, capture_output=True)
    if result.returncode == 0 or not _is_mounted(str(ntfs_mount)):
        return False
    log(
        f"WARNING: {ntfs_mount} may still be mounted; the cleanup umount failed. "
        "Unmount it manually (diskutil unmount) and check its contents."
    )
    return True


def _detach_attached_image(raw_disk: str, fuse_mount: Path, log: LogFn) -> None:
    """Detach *raw_disk* only when it still backs our dislocker-file image."""
    images = _attached_disk_images(HDIUTIL)
    expected = _expected_image_path(str(fuse_mount), "dislocker-file")
    actual = images.get(raw_disk) if images is not None else None
    if actual is not None and _normalized_hdiutil_image_path(actual) == expected:
        subprocess.run(
            [HDIUTIL, "detach", "-force", raw_disk],
            check=False,
            capture_output=True,
        )
    else:
        log(f"raw disk {raw_disk} not verified as our image; left attached — detach manually")


def _validate_volume_label(label: str) -> None:
    """Reject volume labels that are unsafe as /Volumes children."""
    if not is_safe_volume_label(label):
        raise RunnerError("Volume label must be a short filesystem-safe display name")


def _validate_elevated_request(req: MountRequest) -> None:
    """Reject elevated mount requests that fail the shared mount policy."""
    error = elevated_request_error(req.volume, req.readonly, req.volume_label)
    if error:
        raise RunnerError(error)
