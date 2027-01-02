# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Developer / harness-only notes live in [`CHANGELOG.dev.md`](CHANGELOG.dev.md).

## [Unreleased]

### Changed

- Minimum supported Python is now 3.11 (3.10 reached end of life in October
  2026). Use a current macOS Python or Homebrew `python@3.11` or newer.

## [0.7.2] - 2026-12-10

### Fixed

- A mount no longer fails with "exited before creating dislocker-file"
  when dislocker-fuse forks into the background before macFUSE finishes
  the mount. Those false failures left decrypted FUSE mounts behind. The
  forked process's output is drained as it is produced, so a chatty or
  failing daemon cannot block on a full pipe, and its own error is reported
  instead of a bare timeout.
- FAT and ExFAT volumes mount again on macOS versions that serve those
  filesystems only through FSKit. When `mount_msdos` or `mount_exfat`
  reports the filesystem is not available, the app mounts through
  `diskutil` instead, asking for the caller's uid/gid and owner-only
  permissions (mode 700) through `-mountOptions`. Those are requests, not a
  guarantee: if macOS ignores them and the mounted root is group- or
  world-accessible, the mount is refused and unmounted. If that unmount
  fails too, the app warns and leaves the image attached instead of
  detaching it under a live mount.
- The recovery password field now accepts the key with dashes, spaces, or
  no separators, and ignores a pasted newline. The app checks each of the
  eight groups before starting dislocker and before asking for administrator
  rights, so a typo is reported with its group number instead of a bare
  "exited before creating dislocker-file".
- dislocker now runs at ERROR verbosity, so a rejected key or other error
  shows in the log instead of an empty failure.
- Unmounting a volume no longer jumps straight to a forced unmount when it
  is briefly busy after a write. It flushes with `sync`, runs `umount`, then
  a plain `diskutil unmount` that waits for Spotlight and Finder, and only
  forces as a last resort, warning that recently written files should be
  verified once the volume is remounted. A flush that hangs is skipped
  after ten seconds instead of blocking the unmount.

## [0.7.1] - 2026-11-14

### Security

- The administrator dialog now carries a digest of the checkout and a
  small seal program. The root process runs that seal before it imports
  dislocker-ui, and it imports a private copy of the bytes it just
  hashed. Replacing a source file while the dialog is open makes the
  root process exit instead of running the replacement. Importable
  symlinks under `src/` are refused, the same as `sudo ./run.sh`.
  A root-owned `site-packages` directory is not treated as already
  safe: the `dislocker_ui` package bytes are sealed the same way.
  The private copy is created in a root-owned directory, not in the
  caller's temporary directory. A named pipe with an importable name
  is refused without waiting for a writer. The dialog command runs the
  interpreter path the ownership check just approved, rather than
  resolving that path again.
- The dialog refuses a Python interpreter the user can rewrite (pyenv,
  a user-owned Homebrew). Use `sudo ./run.sh` in that case. That launcher
  checks the tree after the password prompt and then starts Python.

## [0.7.0] - 2026-10-17

### Added

- `dislocker-ui.command`: double-clickable launcher. Finder opens
  Terminal for the admin password; the GUI then runs already-root via
  the existing `run.sh`, which re-validates everything. Requires
  macOS 12.3+. The wrapper refuses a symlinked or group/world-writable
  `run.sh` (or repo root) before invoking sudo. A `.app` that elevates
  via an osascript admin prompt cannot work under macOS TCC — the gate
  on removable device opens keys on launch context, not uid — so the
  Terminal-attached `.command` is the supported double-click path.
- README: double-click launch instructions, a macOS 15+ Gatekeeper note
  for zip downloads (System Settings → Open Anyway, or
  `xattr -d com.apple.quarantine`), and a troubleshooting line for
  EPERM mounts (allow Terminal under Removable Volumes / Full Disk
  Access).
- App icon (`assets/icon.png`), shown in the README. The launcher sets
  it as its own Finder icon on first launch; git cannot carry Finder
  icons, and a failure never blocks the launch.
- Help menu Usage now names the double-click launcher alongside
  `sudo ./run.sh`.

## [0.6.0] - 2026-10-04

### Added

- Help menu in the app (About / Usage / Troubleshooting), with the
  troubleshooting list also expanded in the README.
- Expanded README Troubleshooting section covering missing tools,
  ntfs-3g, macFUSE approval, post-`brew upgrade` breakage, and TCC.

### Changed

- Administrator-prompt elevation now refuses when the source scan cannot
  inspect part of `src/` (unreadable or broken entries), with a fix hint.

## [0.5.3] - 2026-10-03

### Fixed

- Unmount is idempotent for stale sessions: targets that are already gone
  (cleared by a reboot) succeed and release the session instead of wedging
  on "not currently mounted" forever.
- Raw-disk detach now verifies the device is still attached as the session's
  own disk image before detaching, so a stale session can never eject a
  reassigned device that reused the old device number.
- A fully-stale session no longer blocks mounting under `sudo ./run.sh`:
  Mount detects it, clears it, and proceeds; sessions from the
  administrator-prompt path still need one click on Unmount. Under
  `sudo ./run.sh` the status line also flags such sessions ("looks stale;
  click Unmount to clean up").
- Session paths are validated before any unmount cleanup runs, so a crafted
  session record cannot drive privileged removal outside the trusted
  staging, temp, and `/Volumes` locations.

### Security

- Session files are opened without following symlinks, and a session file
  read as root must be root-owned or it is distrusted and unmount refuses
  to act on it.
- Unmount refuses to touch a `/Volumes` mountpoint that is now held by a
  different disk device; the session is kept and the error names the
  device, so nothing is yanked out from under another volume.

## [0.5.2] - 2026-09-15

### Security

- `run.sh` now recursively refuses group/world-writable `.py`/`.pyc`/`.so`
  files and descendant directories under `src/` before executing Python as
  root, going beyond the osascript elevation preflight (outright symlink
  refusal, fail-closed scans). A single writable module nested under a 755
  `src/` can no longer trojan the root import. The `src/` self-filter is a
  fixed-string match, and a scan failure aborts with a diagnostic instead of
  silently.
- `run.sh` also gates importable files placed directly under the checkout
  root (importable via cwd on `sys.path`) and cds into the checkout before
  exec, so launching from an untrusted directory cannot shadow the scanned
  tree.
- `run.sh` symlink gate follow-ups: symlinked directories are refused
  outright (importable as packages yet never descended into), importable
  `.py`/`.pyc`/`.so` link names are refused outright (target mode bits prove
  nothing: attacker-owned 0644 or replaceable via a writable parent),
  non-importable links stay allowed so benign resource links cannot block
  startup, and unresolvable entries fail closed.
- Elevation request integrity is now bound to the administrator-authorized
  command: the parent embeds the SHA-256 of the exact request bytes in the
  osascript shell command, and the privileged child rejects any content that
  does not match. A same-user rewrite of volume/readonly during the admin
  prompt no longer redirects the authorized mount.

## [0.5.1] - 2026-08-12

### Security

- Elevation preflight now rejects group/world-writable `.py`/`.pyc`/`.so` files,
  `__pycache__`, and writable descendant directories under the PYTHONPATH
  source root, preventing a trojan-module attack when an attacker shares
  group-write on the checkout. Known non-code directories (build artifacts,
  caches, VCS metadata) are excluded to avoid false positives. Skips the
  recursive scan for pip-installed packages (site-packages) where the package
  manager controls file modes.
- When launched as root (`sudo ./run.sh`), the GUI uses fixed root-managed
  executable paths (`discover_privileged_deps`) instead of PATH-based
  discovery, closing a PATH injection vector for mount tools.

### Changed

- Root-launched GUI (`sudo ./run.sh`) now only trusts dislocker-fuse and
  ntfs-3g from root-managed locations (`/usr/local/sbin`, `/opt/local/sbin`).
  User-owned Homebrew installs remain available for the unprivileged GUI and
  the osascript elevation preflight, but are not executed as root. If tools are
  missing, the GUI shows an actionable message pointing at
  `scripts/install-root-deps.sh`.

## [0.5.0] - 2026-08-07

### Added
- Password visibility toggle button for user password field. Click "Show" to
  reveal password in clear text (default: hidden). Passwords automatically
  re-mask after 30 seconds.

## [0.4.4] - 2026-08-06

### Changed

- Without `ntfs-3g`, the GUI forces read-only (volume type is unknown until
  after decrypt). FAT/ExFAT RO mounts still work; NTFS still requires ntfs-3g.

### Fixed

- `run.sh` writable-path check uses BSD `stat -f` instead of `find -maxdepth`.

## [0.4.3] - 2026-08-06

### Changed

- Core dependency check no longer requires `ntfs-3g`. FAT/ExFAT BitLocker To Go
  volumes can mount with only `dislocker-fuse` + system mount helpers; NTFS still
  needs `ntfs-3g` and fails with a clear error when it is missing.
- `run.sh` documents the checkout-as-root ownership model and refuses
  group-/world-writable launcher/`src` paths before `exec`.

### Fixed

- Installer: explicit `--prefix` wins over a `PREFIX` env default; empty dyld
  target lists are guarded under bash 3.2 `set -u`; manifest re-check messaging
  no longer claims a full TOCTOU close.

## [0.4.2] - 2026-08-06

### Fixed

- FAT/ExFAT mount argv is validated before `subprocess` (physical `/dev/disk*`
  only, safe absolute mountpoints, bounded uid/gid) so untrusted request fields
  cannot reach OS commands.

## [0.4.1] - 2026-08-05


### Fixed

- Main window is raised to the front on launch so it is not hidden behind
  Terminal (or another launcher) on macOS.
- FAT/ExFAT mounts use `-m 700` (owner-readable mode). The previous `-m 077`
  left owner bits clear, so Finder showed a red/empty volume after a successful
  mount.

### Changed

- `run.sh` requires root (`sudo ./run.sh`). Unprivileged launches cannot open
  removable `/dev/disk*` under macOS TCC, so a non-sudo GUI could not complete
  a useful mount.

## [0.4.0] - 2026-08-05

### Added

- BitLocker To Go volumes whose inner filesystem is **FAT32** or **ExFAT** now
  mount after decrypt via system `mount_msdos` / `mount_exfat` (NTFS volumes
  still use ntfs-3g).

## [0.3.1] - 2026-08-05

### Added

- Optional root-managed install script (`scripts/install-root-deps.sh`) that
  builds `dislocker-fuse` and `ntfs-3g` from source and installs them
  root-owned into `/opt/local/sbin` (or `/usr/local/sbin`) so the elevated
  mount flow trusts them. Fully supported on Apple Silicon; on Intel it
  refuses with a clear message when Homebrew owns `/usr/local` (macFUSE's
  libfuse would then load from a user-writable directory).
- The GUI "Privileged tools unavailable" dialog now points at the script.

### Fixed

- Root installer builds dislocker against macFUSE ≥4.10 by compiling with
  `-DFUSE_DARWIN_ENABLE_EXTENSIONS=0` (vanilla FUSE3 API). Without that flag
  AppleClang rejects `getattr`/`readdir` as incompatible with
  `fuse_darwin_attr`.
- Root installer stages dislocker with `DESTDIR` instead of
  `cmake --install --prefix`. Absolute `bindir`/`libdir` install rules were
  writing `/opt/local/lib` during the unprivileged build phase.
- Root installer pins ntfs-3g to the `2026.7.7` release (Darwin
  `getxattr`/`setxattr` position API). The previous `master` tip failed to
  compile against macFUSE fuse2.
- Root installer configures ntfs-3g with `--bindir=$PREFIX/sbin` so
  `ntfs-3g` (a `rootbin_PROGRAM`) lands in the sbin path
  `discover_privileged_deps` accepts. `--sbindir` alone left it in `bin`.
- Root installer recreates versioned `libdislocker.*.dylib` symlinks and
  strips Homebrew `LC_RPATH` entries so `@rpath/libdislocker.0.7.dylib`
  resolves under `$PREFIX/lib` at mount time.

## [0.3.0] - 2026-08-05

### Security

- Hardened the elevated macOS mount flow: root now derives canonical session
  state, diagnostics, and executable paths instead of accepting them from the
  unprivileged request file.
- Elevated GUI mounting accepts physical `/dev/diskN` and `/dev/diskNsM`
  devices only. Regular disk-image files are no longer supported in that flow.
- Added descriptor-safe request reads, strict request/label validation, and
  constrained privileged cleanup. Incomplete unmounts retain state for retry.

### Changed

- The privileged helper runs only root-managed `dislocker-fuse` and `ntfs-3g`
  from `/usr/local/sbin` or `/opt/local/sbin`, plus fixed macOS system tools.
  User-owned Homebrew paths remain useful for GUI preflight but are not executed
  as root.
- The GUI now shows elevated-session status from the canonical root-owned state
  file and reports a missing trusted toolchain before requesting administrator
  authorization.

## [0.2.0] - 2026-07-31

### Added

- macOS administrator elevation for the full mount/unmount pipeline via
  `osascript` (`do shell script … with administrator privileges`), keeping the
  tkinter GUI unprivileged.
- Privileged child module (`dislocker_ui.privileged`) with a mode-0600 request
  file protocol (secrets never in AppleScript).
- Distinct GUI dialogs for authorization cancel vs timeout.

### Changed

- **`ntfs-3g` is required** for both read-only and read/write mounts on modern
  macOS (kernel `mount_ntfs` is unavailable). Stock `mount -t ntfs` path removed.
- NTFS mounts use `allow_other,local,uid=,gid=,umask=077` (plus fmask/dmask) so
  Finder can access elevated mounts without world-readable decrypted data.
- Unmount of an elevated session prompts for admin privileges again (two prompts
  per mount/unmount cycle).

### Security

- Elevation preflight refuses symlink or group/world-writable `src/` /
  Application Support directories.
- Request/log files are mode 0600; log open uses `O_NOFOLLOW` + `fstat` checks.
- Elevation prepare+run is serialized with a per-user lock so a concurrent
  mount/unmount cannot delete another transaction's request or log file while
  an authorization dialog is pending.
- Residual risk documented: BitLocker secrets still appear briefly on
  `dislocker-fuse` argv (visible to `ps`). Elevating from a user-writable checkout
  is no stronger than `sudo ./run.sh`.

## [0.1.6] - 2026-07-31

No user-facing changes; internal version alignment for the elevation track.
Developer/harness details live in [`CHANGELOG.dev.md`](CHANGELOG.dev.md).

## [0.1.5] - 2026-07-31

### Added

- Public-repo meta: `SECURITY.md`, `CONTRIBUTING.md`, `CODEOWNERS`, Dependabot
  version updates, and issue-template contact links for private security reports.

## [0.1.4] - 2026-07-31

### Changed

- FUSE staging directories are created under the process temp dir instead of
  world-writable `/tmp` (Sonar `python:S5443`).

### Fixed

- Reduced cognitive complexity of mount/unmount orchestration helpers.

## [0.1.3] - 2026-07-30

### Added

- Unit tests for `session`, `deps`, and `disks` (pytest).
- Coverage gate on core modules (GUI/runner omitted for now); CI `pip-audit` and
  Semgrep (OWASP Top 10 + Python) on the `[dev]` install / scan set; file
  line-count and complexity (Ruff C901) checks.
- SonarCloud Automatic Analysis support (`.sonarcloud.properties`).

### Changed

- Source file hard line-count cap is **800** (soft warning remains 600).
- CI GitHub Actions pinned to full commit SHAs (checkout / setup-python).
- Semgrep CI container pinned by digest (`1.170.0`).

## [0.1.2] - 2026-07-30

### Changed

- Licensed the project as **GPL-3.0-or-later** (see `LICENSE`). README clarifies
  commercial use + copyleft, and that dislocker / FUSE / ntfs-3g remain separate
  dependencies under their own licenses.

### Fixed

- Track `tests/.gitkeep` so CI `ruff check src tests hooks` does not fail on a
  missing `tests/` directory.

## [0.1.1] - 2026-07-30

### Fixed

- Mount/Unmount error dialogs no longer risk a blank/failed message when showing
  exceptions from a background thread (Tk `after` lambdas now bind the message).

### Changed

- Repository hygiene (CI, pre-commit, Ruff, templates). See `CHANGELOG.dev.md`.

## [0.1.0] - 2026-07-30

### Added

- Initial macOS Python/tkinter frontend for installed `dislocker`.
- Mount / Unmount flow: BitLocker unlock via FUSE, attach raw NTFS image, mount filesystem.
- Unlock methods: user password, recovery password, `.bek` file.
- Read-only mounts by default; optional read/write when `ntfs-3g` is available.
- Dependency detection for `dislocker-fuse`, `hdiutil`, and optional `ntfs-3g`.
- Session state so Unmount can reverse the last successful Mount.
- README install guide for macFUSE and gromgit `dislocker-mac` / `ntfs-3g-mac` (plus mbedtls@3 symlink note when needed).

### Notes

- Does not bundle `dislocker`, macFUSE/FUSE-T, or `ntfs-3g`; those remain system dependencies.
- Writable Finder access on macOS requires a writable NTFS stack (`ntfs-3g` + FUSE), not dislocker alone.
