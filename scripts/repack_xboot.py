#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Replace X-Boot and optional store bindings in an OP8 boot backup, offline.

Inputs are ordinary host files. No device discovery, transport or flashing.
The output has no AVB footer; it is not declared ready for partition writes.
"""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import struct

import libfdt
from formats import MAX_IMAGE, align, arm64_image, boot_v2, dtb, dt_entries

ROOT = Path(__file__).resolve().parents[1]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def string(tree, node, key):
    value = bytes(tree.getprop(node, key))
    if not value.endswith(b"\0") or b"\0" in value[:-1]:
        raise ValueError("expected one FIT string: " + key)
    return value[:-1].decode("ascii")


def subnodes(tree, parent):
    node = tree.first_subnode(parent, quiet=(libfdt.NOTFOUND,))
    while node >= 0:
        yield node
        node = tree.next_subnode(node, quiet=(libfdt.NOTFOUND,))


def has_property(tree, node, name):
    return tree.getprop(node, name, quiet=(libfdt.NOTFOUND,)) != -libfdt.NOTFOUND


def verify_fit(blob, target="oneplus,instantnoodle", roles=("android", "linux")):
    if (len(blob) < 40 or len(blob) > MAX_IMAGE or
            libfdt.fdt_check_full(bytearray(blob), len(blob))):
        raise ValueError("invalid embedded FIT; this is not an X-Boot backup")
    tree = libfdt.Fdt(blob)
    if tree.totalsize() != len(blob):
        raise ValueError("FIT contains unsupported trailing data")
    if string(tree, 0, "xboot,target") != target:
        raise ValueError("FIT target mismatch")
    entries = {}
    for name in roles:
        conf = tree.path_offset("/configurations/" + name)
        if string(tree, conf, "xboot,os") != name:
            raise ValueError("FIT OS mismatch")
        args = string(tree, conf, "xboot,bootargs")
        if len(args) >= 2048:
            raise ValueError("FIT bootargs too long")
        record = {"bootargs": args, "payloads": {}}
        if name == "android":
            record["slot"] = string(tree, conf, "xboot,slot")
            if record["slot"] not in ("a", "b"):
                raise ValueError("invalid Android source slot")
        for kind, expected_type in (("kernel", "kernel"), ("ramdisk", "ramdisk"),
                                    ("fdt", "flat_dt")):
            reference = string(tree, conf, kind)
            if not reference or "/" in reference:
                raise ValueError("invalid FIT image reference")
            node = tree.path_offset("/images/" + reference)
            if (string(tree, node, "type") != expected_type or
                    string(tree, node, "arch") != "arm64" or
                    string(tree, node, "os") != "linux"):
                raise ValueError("unsupported FIT image metadata")
            for forbidden in ("data-offset", "data-position"):
                if has_property(tree, node, forbidden):
                    raise ValueError("external FIT data is unsupported")
            payload = bytes(tree.getprop(node, "data"))
            hashes = list(subnodes(tree, node))
            if not payload or len(hashes) != 1:
                raise ValueError("FIT needs one hash per nonempty payload")
            hash_node = hashes[0]
            if (not tree.get_name(hash_node).startswith("hash") or
                    string(tree, hash_node, "algo") != "sha256" or
                    has_property(tree, hash_node, "ignore") or
                    bytes(tree.getprop(hash_node, "value")) != hashlib.sha256(payload).digest()):
                raise ValueError("FIT SHA-256 mismatch or ignored hash")
            compression = string(tree, node, "compression")
            if kind == "kernel":
                _, info = arm64_image(payload)
                if compression != info["compression"]:
                    raise ValueError("FIT kernel compression mismatch")
            else:
                if compression != "none":
                    raise ValueError("unsupported FIT compression")
                if kind == "fdt" and dtb(payload).totalsize() != len(payload):
                    raise ValueError("FIT DTB size mismatch")
            record["payloads"][kind] = {"bytes": len(payload), "sha256": sha(payload)}
        entries[name] = record
    return entries


def uboot_extent(raw, nodtb=False):
    """Pinned ARM64 start.S places _TEXT_BASE at 64 and _end_ofs at 72."""
    _, info = arm64_image(raw)
    if (len(raw) < 96 or raw[:8] != struct.pack("<II", 0x14000018, 0) or
            struct.unpack_from("<Q", raw, 64)[0] != 0x80080000 or
            info["text_offset"] != 0x80000):
        raise ValueError("expected OP8 X-Boot ARM64 entry/header")
    end = struct.unpack_from("<Q", raw, 72)[0]
    if end < 96 or end > len(raw) or (nodtb and end != len(raw)):
        raise ValueError("expected u-boot-nodtb.bin with a valid _end_ofs")
    return end


def header_id(kernel, ramdisk, vendor_tree):
    digest = hashlib.sha1()
    for payload in (kernel, ramdisk, b"", b"", vendor_tree):
        digest.update(payload)
        digest.update(struct.pack("<I", len(payload)))
    return digest.digest() + bytes(12)


def selector_snapshot(blob, firmware_trial=False):
    """Compare complete fallback trees, allowing only a new store binding."""
    tree = libfdt.Fdt(blob)

    def snapshot(node):
        props = {}
        prop = tree.first_property_offset(node, quiet=(libfdt.NOTFOUND,))
        while prop >= 0:
            value = tree.get_property_by_offset(prop)
            props[value.name] = bytes(value)
            prop = tree.next_property_offset(prop, quiet=(libfdt.NOTFOUND,))
        children = {tree.get_name(child): snapshot(child) for child in subnodes(tree, node)
                    if node != 0 or tree.get_name(child) not in
                    (('xboot-stores', 'xboot-settings', 'xboot-firmware') if firmware_trial else
                     ('xboot-stores', 'xboot-settings'))}
        return props, children

    return snapshot(0)


def repack(source, new_uboot, selector_fit=None, firmware_trial=False):
    if len(source) > MAX_IMAGE:
        raise ValueError("backup exceeds OP8 boot capacity")
    parts = boot_v2(source)
    if struct.unpack_from("<IQ", source, 1632) != (0, 0):
        raise ValueError("recovery DTBO in boot is unsupported; preserve backup")
    if parts["payload_end"] > len(source):
        raise ValueError("truncated boot page padding")
    if source[576:608] != header_id(parts["kernel"], parts["ramdisk"], parts["dtb"]):
        raise ValueError("source Android header ID mismatch")
    entries = verify_fit(parts["ramdisk"])
    fit = parts["ramdisk"] if selector_fit is None else selector_fit
    if verify_fit(fit) != entries or selector_snapshot(fit, firmware_trial) != selector_snapshot(parts["ramdisk"], firmware_trial):
        raise ValueError("selector replacement changed fallback metadata or payloads")
    if firmware_trial:
        from firmware_format import verify_binding
        if libfdt.Fdt(parts["ramdisk"]).path_offset('/xboot-firmware', quiet=(libfdt.NOTFOUND,)) >= 0:
            raise ValueError("Firmware trial requires the ordinary installed selector baseline")
        if b"X-Boot firmware:" not in new_uboot:
            raise ValueError("Replacement lacks dedicated firmware support")
        verify_binding(fit)
    dt_entries(parts["dtb"])
    old_raw, _ = arm64_image(parts["kernel"])
    old_end = uboot_extent(old_raw)
    control = old_raw[old_end:]
    tree = dtb(control)
    if tree.totalsize() != len(control) or not {
            "oneplus,instantnoodle", "qcom,sm8250"}.issubset(
                tree.getprop(0, "compatible").as_stringlist()):
        raise ValueError("missing or incompatible appended OP8 control DTB")
    original_control = control
    if firmware_trial:
        from firmware_format import working_control
        control = working_control(control)
    uboot_extent(new_uboot, nodtb=True)
    new_raw = new_uboot + control
    arm64_image(new_raw)
    kernel = gzip.compress(new_raw, mtime=0)
    # Keep load addresses, board name, cmdline, OS/patch metadata and all other
    # header bytes. Update payload sizes and the legacy image ID as necessary.
    page = parts["page_size"]
    header = bytearray(source[:page])
    struct.pack_into("<I", header, 8, len(kernel))
    struct.pack_into("<I", header, 16, len(fit))
    header[576:608] = header_id(kernel, fit, parts["dtb"])
    output = bytes(header)
    for payload in (kernel, fit, parts["dtb"]):
        output += payload + bytes(align(len(payload), page) - len(payload))
    if len(output) >= MAX_IMAGE:
        raise ValueError("replacement exceeds OP8 boot capacity")
    result = boot_v2(output)
    if (result["ramdisk"] != fit or result["dtb"] != parts["dtb"] or
            arm64_image(result["kernel"])[0] != new_raw or
            verify_fit(result["ramdisk"]) != entries):
        raise ValueError("replacement round-trip mismatch")
    audit = {
        "entries": entries, "fit_sha256": sha(fit),
        "source_fit_sha256": sha(parts["ramdisk"]),
        "selector_binding_replaced": selector_fit is not None,
        "vendor_dtb_sha256": sha(parts["dtb"]), "control_dtb_sha256": sha(control),
        "old_uboot_sha256": sha(old_raw[:old_end]), "new_uboot_sha256": sha(new_uboot),
        "boot_header_os_version": parts["os_version"], "boot_header_preserved": True,
        "preserved_header_exceptions": ["kernel_size", "id"] +
            (["ramdisk_size"] if selector_fit is not None else []),
        "os_payloads_byte_identical": True, "embedded_control_dtb_byte_identical": not firmware_trial,
        "firmware_trial": firmware_trial,
        "source_control_dtb_sha256": sha(original_control),
        "vendor_dtb_byte_identical": True, "source_sha256": sha(source),
        "image_sha256": sha(output), "image_bytes": len(output),
        "source_avb_footer_detected": source[-64:-60] == b"AVBf",
        "avb_footer": False, "flash_ready": False, "hardware_tested": False,
        "device_operations": False,
    }
    files = {"rollback.img": source, "old-xboot.bin": old_raw[:old_end],
             "control.dtb": control, "os-bundle.itb": fit,
             "vendor-dtb.bin": parts["dtb"], "new-outer-kernel.gz": kernel,
             "xboot-test.img": output}
    return files, audit


def checked_file(path, expected):
    path = path.resolve()
    if not path.is_file() or path.stat().st_size > MAX_IMAGE:
        raise ValueError("expected a bounded ordinary image file: " + str(path))
    data = path.read_bytes()
    if sha(data) != expected.lower():
        raise ValueError("input SHA-256 mismatch: " + str(path))
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--image-sha256", required=True)
    parser.add_argument("--uboot", type=Path, required=True)
    parser.add_argument("--uboot-sha256", required=True)
    parser.add_argument("--selector-fit", type=Path,
                        help="optional bound FIT; all fallback properties must stay identical")
    parser.add_argument("--selector-fit-sha256")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    out = args.output.resolve()
    if not out.is_relative_to(ROOT / "artifacts") or out == ROOT / "artifacts" or out.exists():
        raise ValueError("choose a new output directory under X-Boot/artifacts")
    source = checked_file(args.image, args.image_sha256)
    new = checked_file(args.uboot, args.uboot_sha256)
    if bool(args.selector_fit) != bool(args.selector_fit_sha256):
        raise ValueError("selector FIT and SHA-256 must be specified together")
    selector = checked_file(args.selector_fit, args.selector_fit_sha256) if args.selector_fit else None
    files, audit = repack(source, new, selector)
    out.mkdir(parents=True)
    for name, data in files.items():
        (out / name).write_bytes(data)
    audit.update(source=str(args.image.resolve()), uboot=str(args.uboot.resolve()),
                 image=str(out / "xboot-test.img"), rollback=str(out / "rollback.img"))
    (out / "manifest.json").write_text(json.dumps(audit, indent=2) + "\n")
    (out / "SHA256SUMS").write_text("".join(
        f"{sha(data)}  {name}\n" for name, data in files.items()))
    print(json.dumps(audit, indent=2))


if __name__ == "__main__":
    main()
