#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Prepare a RAM-only X-Boot -> UEFI trial; never contacts or flashes a phone."""
import argparse
import hashlib
import json
import struct
from pathlib import Path
import libfdt

from formats import boot_v2
from firmware_format import verify_binding, verify_store
from repack_xboot import checked_file, repack, sha

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("image", "uboot", "firmware"):
        parser.add_argument("--" + key, type=Path, required=True)
        parser.add_argument("--" + key + "-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--payload-store", type=Path, help="verified content-named Linux asset binding")
    args = parser.parse_args()
    source = checked_file(args.image, args.image_sha256)
    uboot = checked_file(args.uboot, args.uboot_sha256)
    firmware = checked_file(args.firmware, args.firmware_sha256)
    manifest = json.loads((args.firmware.parent / "manifest.json").read_text())
    if manifest["image_sha256"] != sha(firmware) or not manifest.get("xboot_handoff"):
        raise ValueError("Firmware must be the explicitly prepared X-Boot consumer")
    if bool(args.payload_store) != bool(manifest.get('large_payload')):
        raise ValueError('Payload binding and firmware reader profile differ')
    store = verify_store(json.loads(args.payload_store.read_text())) if args.payload_store else None
    output = args.output.resolve()
    if not output.is_relative_to(ROOT / "artifacts") or output.exists():
        raise ValueError("Choose a new ignored trial directory")
    # The consumer really checks this data after the firmware handoff. This is
    # neither an ignored dummy initrd nor a claim of Windows disk support.
    payload = b"".join(hashlib.sha256(b"XBOOT-UEFI-PAYLOAD-v1" + i.to_bytes(4, "little")).digest()
                       for i in range(1024**2 // 32))
    baseline = boot_v2(source)["ramdisk"]
    tree = libfdt.Fdt(baseline)
    tree.resize(len(baseline) + len(firmware) + len(payload) + 4096)
    node = tree.add_subnode(0, "xboot-firmware")
    tree.setprop_str(node, "compatible", "xboot,uefi-arm64-v1")
    if manifest.get("usb_log_probe") or manifest.get("usb_log"):
        tree.setprop_str(node, "usb-handoff", "qcom-sm8250-usb2-v1")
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
    binding = verify_binding(selector)
    files, audit = repack(source, uboot, selector, firmware_trial=True)
    output.mkdir(parents=True)
    for name in ("xboot-test.img", "control.dtb", "os-bundle.itb"):
        (output / name).write_bytes(files[name])
    audit.update({"firmware_binding": binding, "working_reservation": {"base": "0x9f800000", "size": "0x800000"},
                  "scope": "RAM-only X-Boot firmware consumer test; not WinPE or partition installation",
                  "rollback_source": str(args.image.resolve()), "rollback_sha256": args.image_sha256})
    (output / "manifest.private.json").write_text(json.dumps(audit, indent=2) + "\n")
    print(json.dumps({key: audit[key] for key in ("image_sha256", "image_bytes", "os_payloads_byte_identical", "firmware_binding")}, indent=2))


if __name__ == "__main__":
    main()
