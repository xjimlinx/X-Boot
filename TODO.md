# X-Boot TODO

Status as of 2026-10-05. Hardware items are the user's to test; the agent does
not touch the device unless the user explicitly authorizes it.

## Devices / portability

X-Boot is a portable multi-OS second-stage bootloader, not an OP8-only
bootloader. It currently targets OnePlus 8 (SM8250) and will grow to more
devices.

- [x] OnePlus 8 / SM8250 (instantnoodle): menu, USB console, Linux/Android
      handoff, 55/55 dual boot — hardware validated.
- [ ] **NX569J — next target device.** Bring up the portability path: framebuffer,
      input, boot payload handoff and a `configs/` packaging profile.
- [ ] Generalize so a new device only implements display/input/payload adapters
      and reuses the canvas menu + design tool (see `docs/MENU_RENDERING.md`).

## Menu / UI
- [ ] Countdown / transition / result pages still compute their layout with
      `xb_menu_layout(c, 6)`, while the menu now has 7–9 entries. On tall
      aspect ratios the unit differs (e.g. 12 vs 13 at 1080x2400), so the
      countdown band is not exactly consistent with the cards. Pass the real
      count.
- [ ] Review the uniform entry height (`XB_ENTRY_H 14`) and the 7–9 item menu
      on the real panel; confirm spacing at 1080x2400.
- [x] Reboot hardware-verified working (2026-10-05). Uses PSCI then a forced
      `qcom,pshold` reset because U-Boot's sysreset walk stops on the PSCI
      `-EINPROGRESS` return.
- [x] Shutdown hardware-verified working: `sysreset_walk(POWER_OFF)` plus a
      direct mapped write of `qcom,pshold` = 0.

## Commands
- [ ] `xboot fastboot` **FAILED on hardware (2026-10-05)** — treated as
      unresolved. Static analysis of the stock ABL shows it selects fastboot
      from the **PMIC PON reboot reason** (`CheckPMICRebootReason`), not from
      the misc BCB. Tried: (a) misc BCB `bootonce-bootloader` via UFS/SCSI,
      (b) PON soft-reboot spare, (c) PON + QCOM watchdog warm reset
      (`qcom_wdt` `wdt_reset`). None entered vendor fastboot. Next: disassemble
      `CheckPMICRebootReason` to find the exact PON register/value, or use
      X-Boot's own fastboot gadget.
- [ ] X-Boot's own fastboot gadget (`CONFIG_USB_FUNCTION_FASTBOOT`) is still
      disabled; if enabled, handle UDC arbitration with `usbacm`.

## Dual boot / A/B
- [ ] Masked `op8-mark-slot-successful`: a slot is never marked successful, so
      the ABL retry count drains and it can switch slots (revert to old).
      **However** the observed revert was never isolated from other agents
      flashing the `boot` partition at the same time; the cause is undetermined.
      Workaround: flash the same image to **both** boot_a and boot_b, and avoid
      concurrent flashing when testing.
- [ ] Manual `fastboot flash misc` writing AOSP `bootloader_control` (slot a
      `successful=1`, `misc` offset `0x800`, CRC32) did **not** stick:
      `getvar slot-successful:a` stayed `no`. So the stock ABL's A/B metadata
      location/format differs from AOSP's, or it re-initializes. Re-investigate.
- [ ] The FIT Android payload is built for slot A. If the ABL ever lands on
      slot B, build a slot-B payload (or relax the slot check) so Android boots.

## Not supported (by design)
- No partition writes, flashing, DFU, mass storage or fastboot in X-Boot — but
  `xboot fastboot` now writes the `misc` BCB and `xboot shutdown` drives
  `qcom,pshold`; both are deliberate, documented exceptions.
