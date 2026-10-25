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

User direction (2026-10-26): use independent FIT files on the existing
unencrypted Linux filesystem first, without repartitioning. New private boot
files may be published in /boot/xboot-store on linux_root, preserving the
existing Linux deployment and matched modules. The user separately authorized
conservative linux_root metadata repair after a verified host rehearsal and
backing up the exact blocks to be overwritten; this does not authorize other
filesystem repairs, formatting, Android userdata changes or partition flashes.
