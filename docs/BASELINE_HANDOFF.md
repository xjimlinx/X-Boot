# X-Boot baseline handoff (2026-10-07)

> 2026-10-12 source-only update: the editor branch is now merged into `main`
> (`1cf619d` at review start). Fastboot's watchdog-pet bug has a source fix,
> Recovery and session-only Settings are added. No device/boot-image operations
> or new hardware validation. See [host review](HOST_REVIEW_20261012.md).
> The branch, deployment and hardware details below are historical.

Notice for the other agents working in the OnePlus 8 workspace. Read this before
touching X-Boot, the dual-boot layout, or the `boot` partitions.

## Where the new baseline is

- Repository: this X-Boot checkout (branch `feature/menu-design-tool`).
- HEAD: `a0d7aba` (editor bake/package/download) — on top of
  `64aa56c` → `c68c481` → `57878dc` → `78e8527` → `5bbc273`.
- `main` still points at `5bbc273` (initial snapshot). The branch is **not**
  merged; treat `feature/menu-design-tool` as the current baseline.
- This is a source/host baseline only. Hardware state is described below and
  is **not** fully validated.

## Firmware behaviour changes vs the old X-Boot

- Menu: one uniform card height for every entry (`XB_ENTRY_H 14` units); text
  scales with the card height and auto-fits (title:subtitle fixed 2:1); the
  bottom key/USB hint lines were removed; brand is `X-BOOT`; the header is one
  centred line; a runtime A/B slot line (`SLOT _a STATE orange`) is drawn.
- Menu is now 9 entries: Android / Linux / Verify / Systems / Console /
  Fastboot / Reboot / Shutdown / Exit (entry cap raised to `XB_MAX_ENTRIES 10`).
- `src/xboot.env`: `xboot_menu_delay=3`; `bootmenu_5=Fastboot`, `_6=Reboot`,
  `_7=Shutdown`.
- `xboot reboot` — hardware-verified working (PSCI then forced `qcom,pshold`).
- `xboot shutdown` — hardware-verified working (PSCI SYSTEM_OFF then a direct
  mapped `qcom,pshold` = 0).
- `xboot fastboot` — **FAILS on hardware, unresolved.** The stock ABL selects
  fastboot from the **PMIC PON reboot reason** (`CheckPMICRebootReason`), not
  the misc BCB. Tried: misc BCB `bootonce-bootloader` (UFS via SCSI), PON
  soft-reboot spare, and PON + QCOM watchdog warm reset (`qcom_wdt`
  `wdt_reset`). None entered vendor fastboot.

## The `boot` partition is not just X-Boot

`boot_a`/`boot_b` is an Android header-v2 image containing:
- `kernel` = `gzip(u-boot-nodtb.bin)` (X-Boot / U-Boot),
- `ramdisk` = `xboot.itb` (FIT with both the Android and the Linux
  kernel/ramdisk/dtb, each with SHA-256),
- `dtb` = OP8 control tree (vendor outer DTB when `abl_shell=android`; the
  U-Boot control tree is appended to `u-boot-nodtb.bin`).

So the OS kernels/ramdisks are embedded in the boot image; X-Boot decompresses
and `booti`-hands off from RAM. Image is ~58 MB (experimental) / 96 MiB
(persistent, AVB footer).

## A/B slot state

- The project masks `op8-mark-slot-successful`, so the active slot is never
  marked successful and the ABL retry count can switch slots (revert to old).
  **Caveat:** the observed "revert to old X-Boot" was not isolated — another
  agent flashing the `boot` partition at the same time could equally explain it.
  Do not treat the A/B explanation as proven.
- Workaround in use: flash the same image to **both** `boot_a` and `boot_b`.
- A manual `fastboot flash misc` writing the AOSP `bootloader_control`
  (slot a `successful=1`, misc offset `0x800`, CRC32) did **not** stick
  (`getvar slot-successful:a` stayed `no`); this ABL's A/B metadata location /
  format differs from AOSP's. Unresolved.
- The FIT Android payload is built for slot A; if the ABL lands on slot B the
  Android entry refuses (Linux is unaffected).

## How X-Boot is built and flashed today

1. `make op8` → `build/op8/u-boot-nodtb.bin`.
2. `python3 scripts/package.py --profile <cfg> --output <dir>` →
   `<dir>/xboot-op8-experimental.img` (header-v2, no AVB).
3. `python3 scripts/prepare_persistent_boot.py --image <exp> --output <dir>-persistent/boot_a.img`
   (96 MiB, AVB footer).
4. Device in vendor bootloader, then `fastboot -s <serial> flash boot_a|boot_b`.
   Guarded wrapper: `scripts/install_boot_entry.py --manifest … --apply`
   (boot_a only). The device serial is read from `OP8_SERIAL` or auto-detected.

Device operations require the user's explicit authorization; do not run
adb/fastboot/flashing/reboots otherwise.

## Design tool / editor

`tools/menu_preview.py` (+ `tools/menu_preview.c`) renders the real canvas and
now can bake the design into the firmware and package/download images:
- `/env` lists each entry's real command from `src/xboot.env`.
- `/package` bakes `tools/bake_theme.py` → `src/xboot_theme_generated.h`,
  runs `make op8`, packages and prepares the persistent image, and returns a
  downloadable boot image. `src/xboot_theme_generated.h` is git-ignored; delete
  it and rebuild to return to firmware defaults.
- Flashing is still manual.

## Records

- `docs/DUALBOOT_DEPLOYMENT_20261004.md` (2026-10-05/07 updates),
  `docs/DESIGN.md`, `docs/MENU_RENDERING.md`, `TODO.md`.
- Latest flashed image: `artifacts/op8-dualboot-lpi-rs5-persistent/boot_a.img`
  (sha `d5cb2444…`), record `artifacts/device-trial-20261004/boot-both-rs5-004838/`.
