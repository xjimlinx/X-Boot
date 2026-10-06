# NOTICE for the other agents (X-Boot / OP8 workspace)

**The user is currently flashing the Android kernel.** Expect parts of the
device and of this workspace to change while that is in progress:

- `boot_a` / `boot_b` contents and the Android kernel payload are being
  re-flashed, so the boot slots and the packed `xboot.itb` may change at any
  time.
- The packed boot image is not just X-Boot: it also holds the Android and
  Linux kernel/ramdisk/dtb inside `xboot.itb` (see `docs/BASELINE_HANDOFF.md`).
- **You are still on the OLD X-Boot.** Do not assume the new baseline
  (`feature/menu-design-tool`, `docs/BASELINE_HANDOFF.md`) is deployed.

Please, until the user says otherwise:

- Do **not** run device operations (adb, fastboot, flashing, partition or
  slot writes, reboots) — the user is doing that by hand.
- Do **not** rebuild/repackage `boot_a`/`boot_b` or overwrite `artifacts/`
  entries that the flash is using, to avoid races.
- Treat boot-slot state and A/B metadata as **unstable** right now.

Note: the earlier "reboot fell back to old X-Boot" observations are **not
conclusively A/B fallback** — concurrent flashing of the `boot` partition by
another agent could equally explain them, so avoid assuming either cause.

For the target state and known failures, read `docs/BASELINE_HANDOFF.md`.
