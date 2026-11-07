# Installed Windows menu preparation

The installed selector still points its Windows entry at RAM WinPE. The
separate native Windows firmware instead selects the exact inner ESP inside
the isolated64GiB store, loads its Microsoft boot manager and transfers a
stopped-HCE platform lease to the Windows storage driver. A normal menu
producer must support that handoff while preserving Android/Linux settings.

The new explicit host profile is:

```sh
python3 scripts/build.py op8 --jobs 32 --installed-windows-menu \
  --output build/installed-windows-menu-op8-20261107
```

It appends **Windows11** in the existing manual firmware slot, keeps all
existing menu numbers and Android/Linux remembered/default selection, and
enables the already implemented stopped-HCE UFS handoff. It does not add a
Windows settings enum or automatically select Windows. The older WinPE menu
still rejects a UFS handoff; native behavior needs the explicit new profile.
Restart probes, autostart, Type-C-console overrides, QEMU and alternate source
trees are rejected for this profile before build output is created.

`prepare_firmware_trial.py --menu --installed-menu` additionally requires the
installed-boot, native BlockIO, runtime-lease and retained-platform firmware
flags, matching normal-menu strings and the existing producer handoff marker.
Both original store/settings nodes are compared in full after repacking.
The old WinPE and standalone RAM-trial modes retain their separate guards.

The shared storage code already refuses another open or state write after a
retained platform handoff. State loading closes its normal owner before the
firmware command arms the explicit transfer. Failed retained handoffs reset
rather than returning to settings with an uncertain storage owner. No new
raw write API, filesystem updater or clock/PHY/SMMU implementation is added.
The combined configuration still needs real-device acceptance.

| Prepared component | SHA-256 |
| --- | --- |
| Currently installed selector, unchanged | `ffeacfa15e07648ce0d65df644092833a8dc73a326b4be3d109f9a4e5a60975e` |
| New menu U-Boot without appended DT | `f1da7228dcb344d2ad2ddb0a9d8be1eb20b02c3c85feedfdf7d9aad3586581c7` |
| New RAM-only menu container | `3606548598771606d367e229b3f096474ac8ef6a390279c4e8ca950e05d234bd` |
| Prepared4GiB native firmware | `6d7a50f19475ee8a5485f1cfbcb95abdc75bebda01779443c16fc2c55626fed3` |
| Existing payload-store FAT | `9a558f9e51074a05525a053e8ebbb72e070b51c7bbe5c46b4e2a54d972a18554` |

Host27 tests passed: menu4 admission cases, menu/rendering8, storage10 and
state5. The32-worker OP8 build and RAM-only repack passed. The actual current
installed-selector backup was hash-checked; `/images`, `/configurations`,
`/xboot-stores` and `/xboot-settings` match the new candidate byte for byte.
The vendor DT and both OS payloads also pass the existing repacker checks.
Use `env -u LD_PRELOAD` for sanitizer checks in this host environment.

Private artifacts: installed-windows-menu-trial-20261107-v1 and
installed-windows-menu-current-binding-check-20261107.private.json. The input
parentb65eec23... is the earlier settings selector, not the currently installed
selector or the correct automatic rollback target. Any later deployment must
bind its own verified currentffeacfa1... image/rollback and retain fastboot.

No phone operation or flash was performed for this preparation. The candidate
has no AVB footer, is marked flash_ready=false and is **not deployed or
hardware accepted**. The active phone is still applying Windows in the
separate burst WinPE trial; its console has reached1.0%. Native DISM,
boot-start driver, BCD and first installed boot must pass before testing this
combined menu. P0 remains unresolved and its reservation is preserved.
