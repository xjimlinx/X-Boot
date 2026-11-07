#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Prepare a RAM-only X-Boot -> UEFI trial; never contacts or flashes a phone."""
import argparse
import hashlib
import json
import struct
import secrets
from pathlib import Path
import libfdt

from formats import boot_v2
from firmware_format import verify_binding, verify_store, snapshot
from repack_xboot import checked_file, repack, sha

ROOT = Path(__file__).resolve().parents[1]


def validate_menu_profile(uboot,manifest,menu,installed_menu):
    if installed_menu and not menu:
        raise ValueError('Installed Windows entry requires the explicit normal menu')
    if not menu:return
    if installed_menu != bool(manifest.get('installed_windows_boot')):
        raise ValueError('Menu label and firmware boot target differ')
    if installed_menu and not all(manifest.get(key) for key in
        ('ufs_native_blockio','ufs_runtime_handoff','ufs_power_handoff')):
        raise ValueError('Installed menu requires the isolated native UFS ownership chain')
    label=b'Windows 11' if installed_menu else b'Windows / WinPE'
    for value in (b'bootmenu_10='+label+b'=xboot firmware; pause\0',
                  b'menucmd=setenv bootcmd run menucmd; xboot menu\0'):
        if value not in uboot:
            raise ValueError('Replacement lacks the explicit normal Windows menu')
    if b'menucmd=sleep 3; xboot firmware\0' in uboot:
        raise ValueError('Autostart trial must not replace the normal menu')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("image", "uboot", "firmware"):
        parser.add_argument("--" + key, type=Path, required=True)
        parser.add_argument("--" + key + "-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--payload-store", type=Path, help="verified content-named Linux asset binding")
    parser.add_argument("--menu", action="store_true", help="require a manual Windows menu and preserve bound Android/Linux settings")
    parser.add_argument("--installed-menu", action="store_true", help="require the explicit installed-Windows menu and native isolated UFS firmware")
    args = parser.parse_args()
    source = checked_file(args.image, args.image_sha256)
    uboot = checked_file(args.uboot, args.uboot_sha256)
    firmware = checked_file(args.firmware, args.firmware_sha256)
    manifest = json.loads((args.firmware.parent / "manifest.json").read_text())
    if manifest["image_sha256"] != sha(firmware) or not manifest.get("xboot_handoff"):
        raise ValueError("Firmware must be the explicitly prepared X-Boot consumer")
    validate_menu_profile(uboot,manifest,args.menu,args.installed_menu)
    if bool(args.payload_store) != bool(manifest.get('large_payload')):
        raise ValueError('Payload binding and firmware reader profile differ')
    store = verify_store(json.loads(args.payload_store.read_text())) if args.payload_store else None
    if manifest.get('ufs_power_handoff'):
        if (args.menu and not args.installed_menu) or store is None or b'XBOOT_UFS_POWER_HANDOFF_V1' not in uboot:
            raise ValueError('UFS handoff requires a paired producer and external payload')
    output = args.output.resolve()
    if not output.is_relative_to(ROOT / "artifacts") or output.exists():
        raise ValueError("Choose a new ignored trial directory")
    # The consumer really checks this data after the firmware handoff. This is
    # neither an ignored dummy initrd nor a claim of Windows disk support.
    payload = b"".join(hashlib.sha256(b"XBOOT-UEFI-PAYLOAD-v1" + i.to_bytes(4, "little")).digest()
                       for i in range(1024**2 // 32))
    baseline = boot_v2(source)["ramdisk"]
    if args.menu:
        original = libfdt.Fdt(baseline)
        for path in ('/xboot-settings', '/xboot-stores'):
            if original.path_offset(path, quiet=(libfdt.NOTFOUND,)) < 0:
                raise ValueError('Menu candidate must preserve existing OS store and settings bindings')
    tree = libfdt.Fdt(baseline)
    tree.resize(len(baseline) + len(firmware) + len(payload) + 4096)
    node = tree.add_subnode(0, "xboot-firmware")
    tree.setprop_str(node, "compatible", "xboot,uefi-arm64-v1")
    if manifest.get("usb_log_probe") or manifest.get("usb_log"):
        tree.setprop_str(node, "usb-handoff", "qcom-sm8250-usb2-v1")
    if manifest.get('ufs_power_handoff'):
        tree.setprop_str(node, 'ufs-handoff', 'qcom-sm8250-ufs-power-v1')
        tree.setprop(node, 'probe-nonce', secrets.token_bytes(16))
    tree.setprop_str(node, "payload-format", "fat32-v1" if store else "crc32-blob-v1")
    for key, data in ((("firmware", firmware),) if store else (("firmware", firmware), ("payload", payload))):
        tree.setprop(node, key, data)
        tree.setprop(node, key + "-sha256", hashlib.sha256(data).digest())
    if store:
        child = tree.add_subnode(node, 'payload-store')
        for key in ('partuuid', 'label', 'fsuuid', 'path'):
            tree.setprop_str(child, key, store[key])
        tree.setprop(child, 'size', struct.pack('>Q', store['size']))
        tree.setprop(child, 'sha256', bytes.fromhex(store['sha256']))
    tree.pack()
    selector = bytes(tree.as_bytearray())
    if args.menu:
        for path in ('/xboot-settings', '/xboot-stores'):
            if snapshot(original, original.path_offset(path)) != snapshot(tree, tree.path_offset(path)):
                raise ValueError('Windows menu changed the existing OS/settings binding')
    binding = verify_binding(selector)
    files, audit = repack(source, uboot, selector, firmware_trial=True)
    output.mkdir(parents=True)
    for name in ("xboot-test.img", "control.dtb", "os-bundle.itb"):
        (output / name).write_bytes(files[name])
    audit.update({"firmware_binding": binding, "manual_windows_menu": args.menu,
                  "installed_windows_menu": args.installed_menu,
                  "ufs_probe": ('windows-runtime-lease-v1' if manifest.get('ufs_runtime_handoff') else 'owned-read-v1' if manifest.get('ufs_read_probe') else 'owned-nop-v1' if manifest.get('ufs_nop_probe') else 'handoff-only-v1') if manifest.get('ufs_power_handoff') else None,
                  "working_reservation": {"base": "0x9f800000", "size": "0x800000"},
                  "scope": "RAM-only X-Boot firmware consumer test; not WinPE or partition installation",
                  "rollback_source": str(args.image.resolve()), "rollback_sha256": args.image_sha256})
    (output / "manifest.private.json").write_text(json.dumps(audit, indent=2) + "\n")
    print(json.dumps({key: audit[key] for key in ("image_sha256", "image_bytes", "os_payloads_byte_identical", "firmware_binding")}, indent=2))


if __name__ == "__main__":
    main()
