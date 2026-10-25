# X-Boot TODO

Status as of 2026-10-05. Hardware items are the user's to test; the agent does
not touch the device unless the user explicitly authorizes it.

2026-10-12 source-only update: [host review](docs/HOST_REVIEW_20261012.md).
The historical fastboot failure remains unverified on hardware; the source now
uses watchdog expiry, not the watchdog pet operation. Recovery and RAM Settings
are implemented; cross-reboot settings/history await a storage backend.
Latest user feedback reports both Recovery and Fastboot cannot be entered;
the tested image identity and failure stage still need confirmation.
See [vendor-mode static review](docs/VENDOR_MODE_REVIEW_20261012.md).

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
- [x] Countdown / transition / result pages formerly computed their layout with
      `xb_menu_layout(c, 6)`, while the menu now has 7–9 entries. On tall
      aspect ratios the unit differs (e.g. 12 vs 13 at 1080x2400), so the
      countdown band was not consistent with the cards. Actual count now
      travels with the canvas; the expanded 11-entry menu also fits its footer.
- [x] Session-only Settings: default OS / last verified request, timeout,
      quiet handoff/kernel logging, graphical/text menu and reset.
- [ ] Persist Settings and last choice across reset using a dedicated, versioned
      configuration store after a read-only UFS backend is available.
- [x] Add vendor Recovery request to the menu.
- [ ] Recovery / Fastboot routing: user reports both fail; identify the running
      image and failure stage, then review the complete vendor reset sequence.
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
      (`qcom_wdt` `wdt_reset`). None entered vendor fastboot. The last attempt
      only petted the watchdog: it did not implement the intended warm reset.
      Source now calls `wdt_expire_now`, validates PON read-back and rolls back
      returned failures. Verify PON retention / ABL routing later on hardware.
- [ ] X-Boot's own fastboot gadget (`CONFIG_USB_FUNCTION_FASTBOOT`) is still
      disabled; if enabled, handle UDC arbitration with `usbacm`.

## Dual boot / A/B
- [ ] Masked `op8-mark-slot-successful`: a slot is never marked successful, so
      the ABL retry count drains and it can switch slots (revert to old).
      **However** the observed revert was never isolated from other agents
      flashing the `boot` partition at the same time; the cause is undetermined.
      Do not treat both-slot flashing as a proven fix or change slots during
      the current Android customization work.
- [ ] Manual `fastboot flash misc` writing AOSP `bootloader_control` (slot a
      `successful=1`, `misc` offset `0x800`, CRC32) did **not** stick:
      `getvar slot-successful:a` stayed `no`. So the stock ABL's A/B metadata
      location/format differs from AOSP's, or it re-initializes. Re-investigate.
- [ ] The FIT Android payload is built for slot A. A slot-B entry needs matching
      slot-B payloads; preserve the strict slot check.

## Not supported (by design)
- No partition writes, flashing, DFU, mass storage or native fastboot gadget.
  Vendor fastboot/recovery requests write PMIC PON only, never misc BCB;
  shutdown drives `qcom,pshold`. No hardware operation was executed this review.
