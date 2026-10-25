# X-Boot workspace

Work only in this repository. Sibling repositories are read-only references.
The user confirms MainlineLinux-OP8 and AOSP-OP8 already run on OP8; preserve
their source trees, configuration, outputs, and deployment state without edits.
Do not contact a phone: no adb, fastboot, device SSH, USB probing, flashing,
partition writes, slot changes, or reboots. Validation is host-side and QEMU-only.
Keep hardware verification claims separate from build and emulation results.

User exception (2026-10-25): the user explicitly authorized contacting this
phone and guarded real-device trials for the independent boot-store loader,
conditional on preserving fastboot recovery. Read-only inspection and temporary
fastboot RAM boots are allowed. Preserve installed boot, ABL/XBL, recovery, slot
B, firmware, calibration and partition layout. This exception does not authorize
partition migration or flashing; retain host/QEMU versus hardware distinctions.
