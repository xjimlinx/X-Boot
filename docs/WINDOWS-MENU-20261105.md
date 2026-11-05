# Windows PE manual boot entry, 2026-11-05

After the user confirmed the phone-powered dock works in WinPE, they requested
persistent deployment. This change adds a manual **Windows / WinPE** entry to
the normal X-Boot menu. It does not install Windows to UFS. Android/Linux
remain the existing independent FIT files with their original embedded
fallbacks and bound settings file.

The new build profile is explicit:

```sh
python3 scripts/build.py op8 --jobs 32 --firmware-menu --output build/windows-menu-op8-20261105
```

It enables the existing firmware command, storage reader and persistent
settings together, without the diagnostic firmware autostart override. The
new entry is appended at index 10, preserving all existing entry numbers,
rescue-console shortcuts, Android/Linux remembered selection and settings
format. Windows PE is selected manually; it does not overwrite the remembered
Android/Linux request or become a new default-settings enum value.

`prepare_firmware_trial.py --menu` requires this normal-menu command and
Windows entry in the replacement binary, rejects the autostart override and
requires the existing store/settings bindings. Both bindings are compared in
full after adding the firmware node. The existing repacker checks all OS
payloads, fallback metadata and vendor DT. The working reservation and P0
reservation remain required by the firmware handoff. CPU P0 is still open.

| Bound component | SHA-256 |
| --- | --- |
| Accepted previous installed selector / rollback | `b65eec234ad495249f4b6e2a7d3ade572e9a43a848587356a27293ca97ba586e` |
| New menu U-Boot without appended DT | `ebfaed94555d4bf0d2b62b716ce4600061bb7a794afe277bd42e037bc7863a0c` |
| New menu RAM container | `b065098d9dd38ceb8eb9acceecc58230cf39750e10ae8bf22c943635480eb803` |
| New boot_a container with AVB NONE footer | `ffeacfa15e07648ce0d65df644092833a8dc73a326b4be3d109f9a4e5a60975e` |
| Accepted WinPE FAT | `b6a76b7385dda456319e6230b2e3856b843fdc7467ae005bd86ea289d3d90c51` |
| Unchanged firmware Image | `19009ac49df03d8dffffd84eb90196e4b71eacdfc10a83957269ce6afa6ded8f` |

WinPE is read from the existing content-named FAT in `/boot/xboot-store` on
the verified Linux filesystem. No new disk layout, Windows partition or
Android userdata write is needed. The AVB footer uses the already accepted
unlocked-device policy; no vbmeta change is made. The installer now accepts
an explicit pinned rollback selector so this update can recover to the
accepted multi-boot selector rather than the original Android-only image.
Path/digest must be supplied together; incorrect or missing digests fail.

At the preparation checkpoint, 32 host regressions, 13 QEMU state scenarios
and four QEMU large-file firmware validation scenarios passed. QEMU results
are not phone/WinPE acceptance. The actual OP8 RAM candidate then reported
the Windows menu entry, loaded existing writable generation-8 settings, and
completed `xboot firmware-check`, including full external FAT SHA-256 and
successful UFS stop. The same RAM menu candidate booted the original native
Linux and SSH worked.

Fresh native inspection matched the old installed boot_a, both independent
OS file hashes, the exact accepted WinPE FAT, settings file ownership/size,
and captured seven protected peer-partition hashes for post-install comparison.
The prepared AVB footer and host installation plan passed. Linux was asked to
reboot normally to bootloader. Actual boot_a installation, readback and normal
boot into the Windows menu remain pending at this checkpoint.

Further work after deployment is USB device-to-PC communication, followed by
UFS driver/resource integration and Windows installation planning. Host-mode
dock usability does not establish USB function-mode or UFS support. Long-load,
hotplug and suspend acceptance for dock power also remain separate.
