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

User exception (2026-10-26, after both independent-file boot/update trials):
the user explicitly authorized installing the prepared independent-file
selector to boot_a, validating normal Android/Linux boots, and restoring the
verified original boot_a if needed. Prepared image SHA-256 is
b419ace935fb9360eca437c8692195430570f8c445d06a844f8acb6339d6a734;
original boot_a SHA-256 is
a58332032df201c8dfbacabd37567785c7fb11ddef2359ddacb7792329c30b2f.
This permits only that boot_a installation and necessary rollback; no GPT,
slot B, recovery, firmware, persist, modem, calibration, vbmeta or Android
userdata writes. Keep installed-boot verification separate from RAM trials.

On this Android build use `adb reboot normal` for controlled normal restarts.
Empty `adb reboot` is translated to `reboot,shell` and can retain the diagnostic
recovery pre-arm. Do not misclassify that routed restart as a CPU hardlockup.

User direction (2026-10-26): after installed dual-file boot acceptance, add
persistent last selection and editable settings. The user explicitly requested
deployment ("那为何还不刷入？"). The validated settings selector may update only
boot_a, with rollback to the accepted independent-file selector b419ace9...
if necessary. Candidate SHA-256:
b65eec234ad495249f4b6e2a7d3ade572e9a43a848587356a27293ca97ba586e.
Settings and their native tool stay only in /boot/xboot-store on linux_root;
the bootloader may update only its explicitly identified preallocated settings
file data records. No general filesystem/partition writer or other protected
area is authorized by this feature request.

User direction (2026-11-05): after confirming the phone-powered dock works in
the RAM WinPE candidate, the user requested "固化吧". This authorizes preparing,
testing and installing a reviewed Windows PE menu selector in boot_a, with
readback and rollback to the accepted b65eec23... selector if necessary.
Preserve both independent Android/Linux files, their embedded fallbacks and
their existing settings binding. Windows is a manual firmware/FAT entry;
this does not authorize a Windows installation, UFS exposure, GPT changes,
other partition writes or new Android userdata writes. The tested WinPE FAT
already resides in the authorized /boot/xboot-store private directory.

Installed checkpoint (2026-11-05): the Windows-menu boot_a was written and
fully read back as ffeacfa15e07648ce0d65df644092833a8dc73a326b4be3d109f9a4e5a60975e.
Normal installed-menu Linux boot/SSH passed; both OS files, settings, WinPE FAT
and seven peer-partition hashes were unchanged. The previous b65eec23... file
remains the verified rollback, not the currently installed selector. See
docs/WINDOWS-MENU-20261105.md; Windows PE screen acceptance is recorded there.

November7 host-only continuation: an explicit --installed-windows-menu build
and --menu --installed-menu repack now pair the existing normal/state menu
with isolated native UFS firmware. OP8 build32 workers,27 focused host tests
and unchanged current-selector OS/config/store/settings comparisons passed.
Candidate36065485... in artifacts/installed-windows-menu-trial-20261107-v1
is RAM-only, not deployed or hardware accepted. It is not permission to flash.
Current installed boot_a remainsffeacfa1.... The candidate's parentb65eec23...
is only the repack input, not the current image/automatic rollback target.
Read docs/INSTALLED-WINDOWS-MENU-20261107.md. The phone's active separate WinPE
installation child is still running at observed1.0%; do not restart it to
test this menu. Native apply/boot driver/BCD and first installed boot remain
pending. Preserve P0 and all original carveouts; short I/O passes do not close P0.


2026-11-08 Linux root space checkpoint: user reported root full; existing normal
Linux showed191MiB free/100%, /boot/xboot-store38GiB.26 obsolete WinPE FATs were
matched to complete existing host originals, with full host/phone SHA, exact
regular-file inode/size and loop-use checks, then only those files unlinked
and directory-fsynced.18857590784bytes freed; root now~17.75GiB available/61%.
Installed-menu/native/reset/USB baseline/new IRQ FATs and all non-FAT files
retained. Full boot_a, both OS FITs, settings and five outer GPT blocks unchanged.
Private plan/results are artifacts/ufs-irq-trial-inputs-20261108-v1.
Publisher now requires2GiB remaining Linux-root space BEFORE creating a staging
file, replacing the inadequate64MiB margin. Four actual publisher unit tests
pass, including low-space refusal with no created file; no automatic deletion.
Existing Linux systemctl reboot --reboot-argument=bootloader succeeded, exact
OP8 fastboot/kona observed. New RAM IRQ WinPE trial033efb25... boot/handoff and
USB communication passed. Initial post-enumeration report shows666 IRQs/DPCs,
zero arm failures, idle queue/full GPT binding. Reset/I/O qualification is now
running; native installed driver remains unchanged. No new boot_a flash.
