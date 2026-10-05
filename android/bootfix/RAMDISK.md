# Independent silent diagnostic ramdisk

The diagnostic ramdisk adds `ro.hardware.sound_trigger.primary=xboot_silent`
to the existing `system/etc/ramdisk/build.prop`, retaining
`ro.hardware.audio.primary=default`. It selects the separate sound-trigger
implementation prepared by the main agent; this ramdisk does not contain that
implementation. Hardware behavior is not verified by these host checks.

`scripts/prepare_android_bootfix_ramdisk.py` splices the original newc archive:
all other raw entry chunks, their metadata/padding, and the archive tail remain
byte-identical. Only the target entry's payload, filesize, and payload alignment
can change. Existing sound-trigger selections are rejected rather than replaced.
The profile changes only the Android ramdisk path and SHA. Existing output files
are refused to preserve prior trial evidence; choose new output paths to rerun.

From this repository:

```sh
python3 -m unittest discover -s tests -p test_android_bootfix_ramdisk.py -v
python3 scripts/prepare_android_bootfix_ramdisk.py \
  --output artifacts/android-bootfix \
  --output-profile configs/local-op8-dualboot-bootfix.json
python3 scripts/package.py \
  --profile configs/local-op8-dualboot-bootfix.json \
  --output artifacts/op8-android-bootfix
python3 scripts/verify.py --output artifacts/op8-android-bootfix
python3 scripts/prepare_persistent_boot.py \
  --image artifacts/op8-android-bootfix/xboot-op8-experimental.img \
  --output artifacts/op8-android-bootfix-persistent/boot_a.img
```

This uses the existing built U-Boot without rebuilding it. The persistent file
is a 96 MiB boot container with an algorithm NONE AVB hash footer; its manifest
states the unlocked/vbmeta-flags requirements. These commands contact no device.

Evidence lives in `artifacts/android-bootfix/ramdisk-verification.json` and
`package-comparison.json`, the package's `aosp-verification.json`, and the
persistent file's `boot_a.manifest.json` / `boot_a.verify.log`. The independent
package comparison confirms the current verified U-Boot and every Linux,
Android kernel, and DTB payload remain unchanged. The FIT container changes
because its Android ramdisk and embedded hash change.
