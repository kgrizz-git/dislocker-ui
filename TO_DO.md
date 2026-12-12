# TO_DO

Open work only for **dislocker-ui**.

## Rules (agents)

- Add new work here when it is actually queued.
- Link the matching plan under [`plans/`](plans/) when one exists.
- **When an item is finished, delete it from this file** — do not accumulate checked-off history here.
- When an entire plan is finished, move it to [`plans/archive/`](plans/archive/) through a pull request and remove its section below. Prefer the implementing pull request while it is still open. Use a small follow-up pull request when that pull request has already merged, when a later check finishes the plan, or when the plan is abandoned. Do not commit that archive on `main`.
- User-visible completions also need `VERSION` + [`CHANGELOG.md`](CHANGELOG.md); harness-only notes go in [`CHANGELOG.dev.md`](CHANGELOG.dev.md).
- See [`plans/README.md`](plans/README.md) for the full plans workflow.

## Next Up

- **Distributable app** ([plan](plans/distributable-app.md)): start with
  the FUSE-T spike (host install, separate prefix) and `setup_check.py` +
  setup panel; then the signed toolchain `.pkg` (self-built LGPL libfuse),
  Mach-O launcher + bundled Python, and the notarized release workflow.
  Keep releases free — FUSE licenses restrict commercial use.

## Active

- Launcher smoke test (0.7.0, [plan](plans/double-clickable-app.md)):
  manual, **non-blocking**. Ran 2026-12-12, but steps 3–4 were not
  confirmed: closing Terminal while mounted must exit the GUI promptly
  with no leftover process, and relaunch must self-heal (or Unmount must
  clear) the stale session without ejecting an unrelated disk
  (`diskutil list` before/after). Re-check when convenient and archive
  the plan once they pass. If step 3 misbehaves, add a wrapper `trap` or
  a SIGHUP handler in `__main__.py` (see the plan).

- Stale-session fix (0.5.3, [archived plan](plans/archive/2026-10-03-stale-session-unmount.md)):
  manual verification only — mount a BitLocker volume, reboot, launch, and
  confirm Mount self-heals (or Unmount clears) with no eject of unrelated
  disks (`diskutil list` before/after).
- Docs/help menu (0.6.0, [archived plan](plans/archive/2026-10-04-docs-and-in-app-help.md)):
  manual verification only — on macOS confirm the Help-only menubar keeps
  Tk's default application menu and Cmd-Q, and that Help merges into
  the system Help menu.
