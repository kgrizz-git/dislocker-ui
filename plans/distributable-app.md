# Distributable app (notarized .dmg + guided setup)

Status: **planned / not started**.
Revision 20 (2026-12-15): fix the sbin through-path to `current/bin`,
refuse unidentified staging, and check the manifest in both directions.
Revision 19 (2026-12-15): review alignments: lock release on all
postinstall paths, gated uninstaller summary, setup check with the
exclusion set and ownership, and minor wording fixes.
Revision 18 (2026-12-15): hold the install lock through post-switch
cleanup, gate the uninstaller's sbin cleanup on an owned `current`,
and exclude `manifest.sha256` from its own hash set.
Revision 17 (2026-12-15): Step 5 fixes: staged-verification failure
branch, `.r<N>` on any unmatched occupant, dangling `current` as
superseded, postinstall-computed manifest, and wording alignments.
Revision 16 (2026-12-15): define the generation identity record and the
repair naming: the staging path stays build-time-stable while a failed
manifest gets a unique `.r<N>` final name; reuse keeps the existing final
name only on an identity-file-plus-staged-manifest match.
Revision 15 (2026-12-13): Step 5 review wording nits: build-time content
hash, under-lock stale-staging cleanup, reuse case in postinstall, and a
defined stale lock.
Revision 14 (2026-12-15): PR #29 review fixes: wait for Installer exit
before detaching, keep the install lock across the pkg payload and clean
stale staging, and never drop the user switch on the Installer launch.
Revision 13 (2026-12-13): follow-up review nits: name the staging path,
make detach attempt-and-report, soften the Revision 10 wording, and
check the Installer launch needs no TTY prompt.
Revision 12 (2026-12-13): the embedded hash is computed once into memory
before the app-signature check, and bootstrap tells the user to relaunch
after the install; the same-uid read-and-restore race is recorded as
accepted residual.
Revision 11 (2026-12-13): bootstrap binds the selected dmg to the
verified app: pinned dmg signature + ticket, read-only mount, and the
pkg SHA-256 must equal the embedded copy before Installer is pointed at
it.
Revision 10 (2026-12-13): first-run bootstrap installs from the read-only
mounted dmg (never the app's embedded pkg), so the mounted image is
read-only and the pkg cannot be modified through the mount; dmg/pkg
signatures and the byte-identity check are the trust gate.
Revision 9 (2026-12-13): Installer opens a root-owned, user-readable copy
of the verified pkg (never the user-writable bundle); the copy is kept
until Installer consumes it and pruned later.
Revision 8 (2026-12-13): CodeRabbit re-review. TO_DO lists the plan's
open queue; Installer launch uses the original readable bundle path and
has a non-helper fallback; the helper passes that path into the GUI env.
Revision 7 (2026-12-12): unique `<version>.<build>` generations so a
rename never targets an existing directory; allow in-bundle symlinks
while rejecting escapes; explain why the nested `sudo -u` needs no TTY.
Revision 6 (2026-12-12): Kilo review. Staging must use a validated
root-owned parent and symlink-refusing copy; helper pins the bundle
identifier and rejects symlinked paths; setup opens Installer in the
user's session, not as root; same-version reinstall and the two pkg
copies are defined.
Revision 5 (2026-12-12): single `current` symlink for atomic tool
switches; setup reports tool provenance and verifies the generation
manifest; first-run bootstrap handled a missing helper; elevation is a
single `sudo`.
Revision 4 (2026-12-12): triaged the CodeRabbit, Greptile, and Sourcery
reviews. Added root staging for the TOCTOU class, pkg notarization and
stapling, a versioned toolchain generation with collision checks, shared
dependency discovery for setup, embedded installer, and version metadata.
Revision 3 (2026-12-12): un-gated after the 0.7.0 launcher smoke run.
Two steps were not confirmed, so they moved to `TO_DO.md` **Active** as
non-blocking manual checks; packaging may start without them.
Revision 2 (2026-10-29): folded in an external read-only review
(Qoder / DeepSeek-Flash) and a license check of libfuse / macFUSE / FUSE-T.

## Goal

An average macOS user downloads a `.dmg`, installs the app and a signed
toolchain package, and is walked through the remaining one-time steps
(FUSE install + approval). No git checkout, no Homebrew, no Xcode.

Honest ceiling: macFUSE's kernel-extension approval can require a reboot
into Recovery to lower security on Apple Silicon (see
`scripts/install-root-deps.sh` notes). The UI must say so up front.

Mac App Store distribution is out of scope (sandbox forbids root, raw
`/dev/disk*`, and spawning `dislocker-fuse`; FUSE cannot ship via the store).
The maintainer has an Apple Developer Program membership, so **Developer ID
signing + notarization** (Application and Installer certs) is available.

## Gate

The 0.7.0 launcher smoke test was run on 2026-12-12. Steps 3–4 (prompt
exit when Terminal closes, stale-session self-heal with no unrelated
eject) were not confirmed, so they stay in `TO_DO.md` under **Active** as
non-blocking manual checks. Packaging may start now: this plan reuses the
Terminal-attached elevation path that shipped in 0.7.0.

## Constraints carried over

- TCC finding from [`double-clickable-app.md`](double-clickable-app.md):
  root spawned via an osascript admin prompt cannot open removable disk
  nodes. Elevation stays **Terminal-attached** (`sudo` in Terminal).
- As root, the GUI only trusts root-owned tools at fixed paths
  (`discover_privileged_deps`: `/usr/local/sbin`, `/opt/local/sbin`).
  Anything installed to `/opt/homebrew/bin` is **invisible** to the root
  GUI. Setup must therefore produce a root-owned toolchain, not a
  `brew install`.
- Do not vendor dislocker **sources** into this repo (AGENTS.md). Building
  and shipping dislocker / ntfs-3g **binaries** (GPL) is a deliberate
  distribution-level exception to AGENTS.md's "inside this repo" non-goal:
  the pkg bundles unmodified upstream binaries into a separate release
  artifact, governed by the GPL source-offer obligations. Nothing is
  added to this repo's source tree or linked into the app, so the
  repo-level non-goal still holds; record the exception (and any
  AGENTS.md wording change) as part of implementation.
- Runtime stays stdlib-only Python.

## Licensing findings (2026-10-29, not legal advice)

Checked primary texts: `macfuse/macfuse` LICENSE.txt,
`macos-fuse-t/fuse-t` License.txt, `macfuse/library` (libfuse fork) repo.

| Component | License | Redistribute in a **free** GPL release? | If **sold** |
|-----------|---------|----------------------------------------|-------------|
| macFUSE package (kext, installer, its binaries) | BSD-style + clause 4: no bundling with commercial software, incl. automated download/install, without written permission | Bundling not needed and not planned; link to official installer | Needs written permission even to auto-download/install |
| macFUSE libfuse **source** (`macfuse/library`) | LGPL-2.1 for the library (`COPYING.LIB`); GPL-2 for utilities | Yes, if we build it ourselves from source: ship notices, source offer, dynamic link (user can replace dylib) | LGPL itself permits it; **unclear** whether macFUSE clause 4 also attaches to the libfuse dylib copied out of macFUSE's binary package — avoid by building from source |
| FUSE-T binary | Free for non-commercial use; commercial use / bundling needs a commercial license | Link to official installer | Commercial license needed (and "commercial use" may cover users, not only bundling — unverified) |
| FUSE-T's libfuse | LGPL (fork of osxfuse/fuse) | Yes, with LGPL obligations | Same as left; FUSE-T runtime still needs its license |
| dislocker | GPL-2.0-or-later (verify at pinned commit) | Yes, binaries + corresponding source | Yes (GPL permits sale), source still required |
| ntfs-3g | GPL-2 (library LGPL) | Yes, binaries + source | Yes, source required |

Consequences:

- **Today's `install-root-deps.sh` copies macFUSE's libfuse dylib** out of
  the user's macFUSE install into `$PREFIX/lib`. That is fine on the
  user's own machine. For a *redistributed* `.pkg`, build libfuse from the
  `macfuse/library` source at a pinned tag instead of copying macFUSE's
  binary, so only LGPL terms apply.
- **Keep the release free** (donations OK) unless written permission is
  obtained from the macFUSE author and/or a FUSE-T commercial license.
  Charging money turns "user installs FUSE themselves" into a grey area
  under both FUSE licenses' "commercial" wording.
- Never bundle or silently download macFUSE or FUSE-T; the setup panel
  links to their official pages and the user installs them.

## Architecture (revised)

Release artifact: one notarized `.dmg` containing

1. **`Dislocker UI.app`** — thin launcher + bundled Python (option A1).
   Its `Contents/Resources/` carries the canonical stapled toolchain pkg
   for the helper-present setup path. The dmg also has a byte-identical
   top-level copy used by first-run bootstrap from the read-only mounted
   image; release checks compare both hashes.
2. **`Dislocker UI Tools.pkg`** — signed (Developer ID Installer),
   notarized, and stapled; installs prebuilt, root-owned
   `dislocker-fuse`, `ntfs-3g`, and the self-built LGPL libfuse. The
   binaries appear in `/opt/local/sbin` (the default prefix) as
   root-owned symlinks into a versioned generation under
   `/opt/local/lib/dislocker-ui/<version>.<build>/` (or a `.r<N>`
   repair); every path stays
   inside the root GUI's trusted roots (`discover_privileged_deps`, which
   checks `/usr/local/sbin` first). Built in CI from pinned commits with
   SHA-256-verified sources, reusing the installer's prefix choice,
   `-DFUSE_DARWIN_ENABLE_EXTENSIONS=0`, fuse3 requirement, and
   dyld-closure verification. Unlike the source-checkout installer, which
   links Homebrew `mbedtls@3` and vendors the dylib, build mbedtls@3
   statically from the official source tarball.
3. `LICENSES/` + `SOURCE.txt`: license texts and attribution for every
   shipped component, and source-offer URLs for every GPL/LGPL binary
   (tagged source tarballs attached to the release). **mbedtls@3** is
   statically linked into dislocker and is dual-licensed Apache-2.0 OR
   GPL-2.0-or-later (verify at the pinned version): ship under the
   GPL-2.0-or-later option, matching the GPL toolchain, with its
   copyright notice and a source-offer entry for the exact mbedtls
   version used.
4. Uninstaller script for the pkg payload: pkgutil receipt (package id
   and sbin paths; its bom lists the staging path, not generations) +
   generation identity and manifest; when `current` resolves into a
   generation whose root-owned `identity` file names our package id,
   removes the `/opt/local/sbin` symlinks that point through it and
   `current` itself; when `current` has no directory entry (per `lstat`;
   a dangling symlink counts as present and takes the leave branch
   below), removes only the two
   sbin symlinks whose raw `readlink` target is exactly our through-path
   (no normalization: the raw string must equal that literal target, so
   a target with extra `.` or `..` components cannot match), then
   proceeds to the
   generation sweep; when `current` points to a foreign generation or
   dangles, leaves both in place; always removes
   every generation directory whose root-owned `identity` file names our
   package id; leaves foreign files in shared paths alone.

`install-root-deps.sh` stays for source-checkout users; the pkg is the
download path. The pkg uses the generation layout; `install-root-deps.sh`
must be migrated to it before the two are treated as producing the same
layout (tracked in the checklist).

### Toolchain layout and install safety

- **Versioned generation with one switch point.** The `pkgbuild` payload
  installs into a staging directory
  `/opt/local/lib/dislocker-ui/.staging-<build>/` (`<build>` is a
  build-time content hash, so `pkgbuild` can target a stable staging path)
  with the binaries and dylibs; a postinstall script computes
  `manifest.sha256` over the staged files (every regular file except
  `identity` and `manifest.sha256` itself, each with its SHA-256), writes it,
  and then writes the root-owned `identity` file (package id, version,
  build, and the SHA-256 of `manifest.sha256`) last, so nothing depends
  on archive extraction order. A manifest check passes only in both
  directions: every regular file except `identity` and `manifest.sha256`
  itself is listed with a matching SHA-256, and every manifest entry
  names an existing regular file whose SHA-256 matches.
  The preinstall script takes the install lock before the payload runs
  and, while holding it, handles any leftover `.staging-*` directory
  from an interrupted install: one carrying our root-owned `identity`
  file is removed (a removal failure aborts the install); one without
  it is unidentified — it predates the `identity`-last write or is
  foreign — so preinstall refuses the install, naming the path and the
  manual cleanup step (remove that directory only after confirming it
  is safe to do so, and never delete content identified as foreign),
  rather than extracting into it or deleting unknown content.
  The payload therefore always extracts into an absent staging path.
  The postinstall verifies the staged manifest in both directions
  as defined above — if that verification fails it removes staging,
  releases the lock, and fails the install, leaving any existing
  generation and `current` (root-owned, pointing at one complete
  generation) untouched — then finalizes: if the identity record below shows
  a complete matching generation already exists, it reuses that existing
  final name (re-pointing `current` at it when needed) and discards
  staging; otherwise it renames staging to a
  fresh unique final name — normally
  `/opt/local/lib/dislocker-ui/<version>.<build>/`, or
  `<version>.<build>.r<N>` (lowest N with no directory entry at all per
  `lstat`) when that name is taken by any generation of ours that the
  record did not match (manifest missing or failing, or complete but
  superseded) — then replaces the `current` symlink via `rename(2)` of a
  fresh temp symlink (the atomic form; `ln -sfh` is a non-atomic
  fallback, never plain `mv`, which would move into a
  symlink-to-directory target). On either finalizing path, while still
  holding the lock, it removes every superseded generation of ours that
  `current`
  no longer points at (never a foreign directory; removal failures warn
  and leave the unreferenced generation in place), then releases the
  lock. Holding
  the lock through cleanup prevents another install from selecting a
  generation mid-cleanup and guarantees `current` points at an existing
  generation throughout. The staging path
  never changes for a repair; only the final name gains the repair
  suffix. The permanent `/opt/local/sbin` symlinks
  (`dislocker-fuse`, `ntfs-3g`) point through `current`, for example
  `../lib/dislocker-ui/current/bin/dislocker-fuse`. One atomic switch
  moves every tool and dylib together, and no rename ever targets an
  existing generation.
- **Same-version reinstall and generation identity.** A generation is
  **ours** when it carries a root-owned `identity` file naming this
  package's id (any version or build recorded there); it is **matching
  this build** when it is ours, its recorded version and build equal the
  staged build's, its `manifest.sha256` is byte-identical to the staged
  manifest and passes the both-directions check, and the `identity`
  file's recorded manifest digest matches the manifest on disk.
  Preinstall evaluates ownership only (the root-owned `identity` file
  names our package id) for the
  collision refusal; the postinstall, after computing the staged
  manifest, decides reuse versus a new generation: a matching record
  reuses the existing final name (re-pointing `current` at it when
  needed); an ours-but-incomplete generation (identity match, manifest
  missing or failing) takes the repair path with a unique final name;
  an ours generation that is complete but not matching this build
  (older version, or a superseded repair) is superseded and left in
  place for post-switch cleanup; anything else is foreign and refused by
  name. Never write into, or rename over, a live generation.
- **Collision policy and lock.** The preinstall script acquires the
  install lock before the payload runs, reclaiming a lock whose holder
  process is gone (implementation names a keeper process or the
  Installer PID as the holder, since preinstall exits before the payload
  runs). It resolves `current` and the `/opt/local/sbin`
  symlinks first, then refuses, naming the path, a target the identity
  record above does not identify as ours; a `current` whose target has
  no directory entry is superseded under the lock (replacing a dangling
  symlink cannot lose data), since setup offers an install exactly when
  the toolchain is missing. It never overwrites MacPorts or Homebrew files. An older or failed generation
  of ours is superseded or repaired, never refused. A live lock makes a
  concurrent install fail cleanly instead of sharing staging. The
  uninstaller takes the same lock, first verifies how `current`
  resolves: if it resolves into a generation whose root-owned
  `identity` file names our package id, it removes the
  `/opt/local/sbin` symlinks that point through `current` and `current`
  itself; if `current` has no directory entry (per `lstat`; a dangling
  symlink counts as present and takes the leave branch below), it
  removes only
  `/opt/local/sbin/dislocker-fuse` and `/opt/local/sbin/ntfs-3g` whose
  raw `readlink` target is exactly
  `../lib/dislocker-ui/current/bin/<name>` — compared unnormalized, so
  extra `.` or `..` components cannot match and no unrelated link
  can smuggle in — and already broken, then
  proceeds to the generation sweep below; if `current` points to a
  foreign generation (or
  dangles), those links are left untouched. It
  then removes every generation directory whose root-owned `identity`
  file names our package id, leaving anything foreign.
- **Why a generation:** shared `/opt/local` is MacPorts' prefix, and the
  source-checkout installer writes to the same paths. Generation +
  manifest keeps the package atomic, uninstallable without collateral
  damage, and distinguishable from an `install-root-deps.sh` install.

### A. App packaging options

| Option | How | Pros | Cons |
|--------|-----|------|------|
| **A1. Thin launcher .app + bundled Python** (recommended) | `Contents/MacOS/launcher` (prefer a tiny signed Mach-O; shell script only if spike shows Gatekeeper accepts it) runs `open -a Terminal` on a bundled `.command`. The `.command` invokes the root-owned launcher helper via `sudo`; the helper verifies the bundle, stages a root-owned copy, re-verifies, and execs the bundled interpreter. Python from python-build-standalone (PBS) in `Contents/Resources/python`. | No system Python/CLT; no py2app; proven elevation path; no user-owned bundle runs as root | ~40–60 MB; sign every Mach-O; track PBS for CVEs |
| A2. Launcher .app, system Python | Uses `/usr/bin/python3` | Tiny | CLT stub on clean Macs; old Apple Tk |
| A3. py2app / PyInstaller | Frozen app | Familiar | Previously rejected (Tk fragility); still needs Terminal handoff |

### Security requirements for the root-run bundle

- **Pinned signature check, before and after sudo.** In the unprivileged
  `.command` and again as root: `codesign --verify --strict` against a
  designated requirement pinning our **Team ID and bundle identifier**
  (`-R '=identifier "<BUNDLEID>" and anchor apple generic and certificate
  leaf[subject.OU] = "<TEAMID>"'`), plus `spctl -a -t exec`. A bare
  `codesign --verify`, or a Team-ID-only pin, would accept any bundle from
  that team. Avoid `--deep`; sign inside-out.
- **Ownership and root staging:** a Finder-dragged app is owned by the
  user, so a "refuse if user-writable" gate would always fail. Decision:
  verify the pinned signature, then copy the bundle into a private
  staging directory whose parent is validated root-owned and free of
  group/world write permission (`/private/var/root`, the same rule as
  `checkout_seal._ROOT_SEAL_PARENTS`); never honor the caller's `TMPDIR`
  or any user-writable parent. Reject a symlinked bundle root or any
  symlinked ancestor of the app path. Inside the bundle, copy symlinks as
  symlinks without dereferencing (PBS and frameworks need them) and
  reject any absolute or `..`-escaping target, so nothing outside the
  bundle is pulled in; hash regular files in the manifest, re-verify the
  signature and that manifest on the copy, then exec only from the copy,
  keeping its device/inode identity until `exec`. If no validated parent
  exists, abort with an error; do not fall back to a temp directory.
- **Root-owned launcher helper:** the toolchain pkg installs
  `/opt/local/sbin/dislocker-ui-launch` (root-owned, signed). The bundled
  `.command` runs `sudo /opt/local/sbin/dislocker-ui-launch <app>`, so
  root executes only root-owned code before the staged copy exists. The
  helper canonicalizes `<app>` (`realpath`), rejects a symlinked bundle
  root or symlinked ancestor, requires a directory with exactly the
  expected bundle identifier and executable, and enforces the
  bundle-ID + Team-ID requirement before copying. This is the same
  pattern as `checkout_seal.py` for source checkouts.
- **First run without the helper:** if the helper is absent, the
  `.command` does not `sudo` and does not open the app's embedded pkg.
  It binds the dmg to the app before pointing at it, and aborts with the
  download URL on any failure:
  1. read the embedded pkg once and compute its SHA-256 into memory
     before any signature check; retain only the digest and never re-read
     the bundle, so a later change cannot alter the expected hash;
  2. verify the app's pinned signature; a bundle tampered with before or
     during that single read fails this check (apart from the documented
     read-and-restore race), and no later swap changes the digest;
  3. ask the user to select the Dislocker UI dmg (re-download if it was
     deleted), verify its Developer ID signature against the pinned Team
     ID and its notarization ticket (`codesign --verify`,
     `codesign -dv` TeamIdentifier, `xcrun stapler validate`,
     `spctl -a -t open --context context:primary-signature`);
  4. mount it read-only (`hdiutil attach -readonly -nobrowse`; releases
     are UDZO images) and require the top-level `Dislocker UI Tools.pkg`
     SHA-256 to equal that digest;
  5. open the pkg with Installer and keep the image mounted until
     Installer has exited (`open -W`); then detach. If Installer stays
     open or the exit cannot be observed, leave the image mounted and
     print how to eject it rather than detaching under a live Installer.
  After Installer finishes, relaunch the app so the now-installed helper
  starts the GUI and the setup panel re-checks dependencies; the
  bootstrap prints that instruction before the install. Installer
  independently verifies the pkg's Developer ID Installer signature and
  notarization ticket on the bytes it reads, so even a modified image
  cannot install unsigned code. The helper-present path is unchanged,
  and the helper never has to bootstrap itself.
- **Sanitized root environment**, mirroring `run.sh` / `elevate.py`:
  the already-root helper execs
  `/usr/bin/env -i PATH=/usr/bin:/bin:/usr/sbin:/sbin HOME=…
  SUDO_UID=… SUDO_GID=… APP_INSTALLER=<verified pkg copy>
  <stage>/python3 -I -B -m dislocker_ui`
  directly — one `sudo`, no nested elevation. `-I` isolates (ignores
  `PYTHON*` env and user site); `-B` writes no `__pycache__`, which would
  also break the signature. No `DYLD_*` passes through (`env -i`;
  hardened runtime also strips them).
  Because `-I` ignores `PYTHONPATH`, the build must **install
  `dislocker_ui` into the bundled interpreter's `site-packages`**
  (`<bundle>/python3 -m pip install --no-deps --no-compile .` at build
  time, before signing) so `-m dislocker_ui` resolves inside the seal.
- **No writes into the bundle** at runtime; ship precompiled `.pyc`
  inside the signed seal or none at all.
- **App Translocation:** if launched from the dmg or a quarantined
  Downloads copy, the path is under `AppTranslocation`; detect and show
  "Move to Applications first" instead of handing a translocated path
  to Terminal.
- **Architecture: arm64 (Apple Silicon) only** — decided 2026-10-29.
  Apple sold its last Intel Mac in June 2023 and announced macOS 26 as
  the last Intel-supporting release. Ship only arm64 slices (launcher,
  PBS, toolchain) so macOS itself refuses to launch on Intel; add a
  pkg `hostArchitectures="arm64"` check and state it on the download
  page. Revisit universal2 only
  on user demand. Set `LSMinimumSystemVersion` ≥ 12.3 (launcher
  already relies on `readlink -f`).

### B. Guided first-run setup

New non-GUI module `setup_check.py` returns ordered steps with status;
`gui.py` renders a setup panel before the main UI (also Help → Setup).

1. **FUSE layer** — detect macFUSE (≥4.10 with fuse3) or FUSE-T (if the
   spike passes). Open the official download page; show the kext approval
   steps (System Settings → Privacy & Security; Recovery reduced-security
   on Apple Silicon). Never auto-download.
2. **Toolchain pkg** — call `deps.discover_privileged_deps()` itself (same
   `/usr/local/sbin` then `/opt/local/sbin` order and root-owned policy)
   and report the selected path plus provenance:
   - if it resolves through `/opt/local/lib/dislocker-ui/current`,
     require that generation's root-owned `identity` file to name our
     package id, require every `manifest.sha256` entry to name an
     existing regular file whose SHA-256 matches, reject any other
     regular file in the generation (other than `identity` and
     `manifest.sha256` itself) that the manifest does not list, check
     the manifest digest recorded in `identity`, and report "managed by
     this installer" only when all match;
   - if it is a root-owned tool outside our generation (for example
     `/usr/local/sbin`), report "trusted, not managed by this installer",
     allow mounting, and offer the pkg without claiming our generation is
     active;
   - if missing, or the selected generation fails its manifest check,
     offer "Install toolchain". The root GUI must not call `open` itself
     and must not open the user-writable app bundle. The helper
     materializes the **verified** embedded pkg as a root-owned,
     user-readable copy: `mktemp -d` under `/private/var/tmp` with a
     `dislocker-ui-installer.` prefix, directory mode 0755, pkg mode
     0444, hash equal to the staged pkg. It passes that path as
     `APP_INSTALLER`, and setup runs
     `launchctl asuser "$SUDO_UID" sudo -u "#$SUDO_UID"` with
     `open -a Installer "$APP_INSTALLER"`, so Installer runs as the
     invoking user and reads a copy nobody can modify. Keep the copy
     until Installer has consumed it; prune stale
     `dislocker-ui-installer.*` directories at launch and after a
     successful install. If the copy cannot be created, print its
     intended path plus the download URL and ask the user to install it
     manually; never fall back to the user-writable bundle.
3. **Advisory detection** — also look in `/opt/homebrew/bin`,
   `/usr/local/bin`, and `/opt/local/bin`, and report "installed but not
   trusted (not root-owned in a trusted path)" distinctly from "not
   installed". An advisory path never satisfies a required step.
4. **ntfs-3g** — required for NTFS mounts; part of the same trusted
   discovery (the pkg installs it).
5. **Recheck**; proceed when required deps are present.

### C. (Deferred) SMAppService privileged helper

No Terminal window. Needs an XPC helper (likely Swift), rewrite of
`elevate.py` / `privileged.py`; **unverified** against the TCC
removable-volume gate. Not part of this plan.

## FUSE-T validation spike

Question: does dislocker built against FUSE-T's libfuse mount a BitLocker
volume, and can ntfs-3g (also FUSE) and `mount_msdos` / `mount_exfat`
mount the resulting `dislocker-file`? **Unconfirmed**; ntfs-3g-on-FUSE-T
has open upstream reports (tuxera/ntfs-3g#130).

Extra concerns from review:
- FUSE-T serves the filesystem over a **loopback NFS server**. A root-run
  `dislocker-fuse` would then run that server as root — evaluate
  exposure (bind address, auth) before recommending it.
- Adopting FUSE-T needs a second build recipe (no macFUSE `fuse3.pc`,
  different libfuse), i.e. two toolchain pkgs or a runtime choice.

Environment (Docker cannot run macOS):
- **Host test on this Mac** (preferred, no Windows needed): install FUSE-T
  alongside macFUSE; build dislocker/ntfs-3g into a separate prefix under
  `tmp/` (never over `/usr/local/sbin`). Test with the real drive by
  pointing the binaries at it directly. Rollback: uninstall FUSE-T; the
  existing macFUSE toolchain is untouched (coexistence unverified —
  confirm first).
- **macOS VM** (tart/UTM) if isolation is wanted; needs a throwaway
  BitLocker image made on Windows (stored under `tmp/`, never committed).

Checklist:
- [ ] Confirm FUSE-T + macFUSE coexist
- [ ] Build dislocker + ntfs-3g against FUSE-T into `tmp/fuse-t-prefix`
- [ ] RO mount: NTFS via ntfs-3g, FAT/exFAT via system helpers
- [ ] Clean unmount via `unmount_steps.py` flow
- [ ] Assess root NFS server exposure
- [ ] Record result; pick default FUSE layer

## Release pipeline

Tag `vX.Y.Z` (matches `VERSION`) → GitHub Actions on an **arm64** macOS
runner (`macos-15`, Apple Silicon; pin the label, don't use
`macos-latest`, and don't use `-intel`/`-large` labels which are x86_64):

0. Assert `[ "$(uname -m)" = arm64 ]`; fail the job otherwise, before
   checks or builds run. Create the temporary keychain (import both
   certs, `set-key-partition-list`), delete it at the end.
1. Run existing checks.
2. Fetch PBS + dislocker + ntfs-3g + libfuse + **mbedtls@3** sources at
   pinned versions; verify SHA-256 (supply chain). mbedtls comes from
   the official **source tarball** (not Homebrew), built static, with
   its version + SHA-256 recorded next to the others in a
   `scripts/deps.lock`-style manifest; CMake/pkg-config may come from
   the runner image (build-time only, not shipped).
3. Build the toolchain into a staging root; sign every Mach-O inside-out
   (`--options runtime --timestamp`) **before packaging**; build the
   generation layout and `.pkg` (`pkgbuild` / `productbuild`) from that
   signed stage; sign the pkg with Developer ID Installer.
4. Notarize the `.pkg` (`xcrun notarytool submit --wait`), then
   `xcrun stapler staple` and `stapler validate` it. Gatekeeper assesses
   the installer itself, so the dmg's ticket is not enough.
5. Assemble `.app` (`scripts/build-app.sh`): install `dislocker_ui` into
   the bundled interpreter's site-packages, write `VERSION` where
   `_read_version()` expects it (or switch that reader to distribution
   metadata), embed the stapled pkg in `Contents/Resources/`, then smoke
   with the bundled interpreter: define `BUNDLED_PYTHON` as
   `$app/Contents/Resources/python/bin/python3`, verify it exists, then
   `"$BUNDLED_PYTHON" -I -c "import tkinter as t; r = t.Tk();
   r.destroy()"` (loads Tk, not just Tcl; GitHub macOS runners have a
   window server session), `"$BUNDLED_PYTHON" -I -c "import
   dislocker_ui"`, a check that `dislocker_ui.__version__` matches
   `VERSION` (not `0.0.0`), and `otool -L` shows no system Tk/Python.
   Sign every Mach-O inside-out, then the bundle.
6. Assert the top-level pkg is byte-identical to the embedded copy, then
   build the read-only compressed image (`hdiutil create -format UDZO`),
   sign it; notarize, `stapler staple`, `stapler validate`, then
   `spctl -a -t open --context context:primary-signature -vv`.
7. Upload to a GitHub Release with the `CHANGELOG.md` section, source
   tarballs, and SHA-256 sums.

Secrets (GitHub Actions, names TBD): Developer ID Application cert and
Developer ID Installer cert (.p12, base64) and passphrase; App Store
Connect API key ID, issuer ID, and .p8. Never commit them.

Optional later: Homebrew cask in a personal tap pointing at the release;
update check (manual re-download for now).

## Checklist

- [x] Gate: 0.7.0 launcher smoke test run; residual manual checks
      tracked in `TO_DO.md` as non-blocking
- [ ] FUSE-T spike
- [x] Architecture: arm64-only (decided)
- [ ] CI toolchain build (pinned, hashed) incl. self-built LGPL libfuse
- [ ] Toolchain layout: versioned generation, one `current` switch,
      identity record, `.r<N>` repair, manifest, collision policy,
      manifest-based uninstaller
- [ ] Migrate `install-root-deps.sh` to the generation layout, or drop the
      parity claim
- [ ] Record the release-artifact bundling exception in AGENTS.md (or
      confirm current wording covers it)
- [ ] Root-owned launch helper (bundle-ID pin, symlink refusal) + root
      staging copy in a private parent (TOCTOU seal); first-run pkg
      bootstrap
- [ ] Signed + notarized toolchain `.pkg` and uninstaller
- [ ] Notarize/staple the pkg itself, then the dmg
- [ ] `scripts/build-app.sh`: Mach-O launcher, bundled `.command`, PBS
- [ ] Pinned-signature + env sanitization + translocation checks;
      security review
- [ ] `setup_check.py` + tests; setup panel in `gui.py`; help text;
      app embeds the stapled pkg
- [ ] Bundle `VERSION`/metadata; smoke asserts `__version__`
- [ ] LICENSES / third-party notices / source offer in dmg + release
- [ ] Local signing + notarization dry run
- [ ] `release.yml` workflow + secrets
- [ ] README "Download" section; CHANGELOG + VERSION bump (0.8.0)
- [ ] Manual smoke test on a clean macOS (VM) from download to mount;
      confirm the `launchctl asuser` Installer launch needs no TTY or
      password prompt; if it does, fix the launch while keeping an
      explicit user switch (never drop `sudo -u` and run Installer as
      root)

## Risks

- Root-run bundled interpreter: mitigated by the root-owned launcher and
  a re-verified root staging copy; the residual risk is signing-key
  compromise, not a user-writable bundle swap.
- Shared `/opt/local` prefix: preinstall refuses foreign files and the
  uninstaller skips them, but a MacPorts upgrade can still replace our
  symlinks; setup detects a missing/mismatched generation and offers the
  pkg again.
- Bootstrap digest: the embedded-pkg SHA-256 is computed once into
  memory before the app-signature check, so a later swap cannot change
  it; a same-uid attacker that replaces the pkg only for that single read
  and restores the seal before verification is an accepted residual
  (there is no root at that point). Installer's own signature and ticket
  check still refuses unsigned payloads.
- macFUSE approval remains a hard UX step if FUSE-T fails.
- License drift: re-check macFUSE / FUSE-T terms each release; do not
  charge without written permission.
- Maintaining a second (pkg) build path alongside `install-root-deps.sh`.
