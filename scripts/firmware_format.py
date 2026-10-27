#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Explicit firmware trial binding and a single early working reservation."""
import hashlib
import struct
import libfdt

from formats import dtb

WORKING = "/reserved-memory/xboot-uefi-working@9f800000"
P0 = "/reserved-memory/xboot-cpu-p0@a1e00000"


def text(tree, node, name):
    raw = bytes(tree.getprop(node, name))
    if not raw.endswith(b"\0") or b"\0" in raw[:-1]:
        raise ValueError("Not one firmware string")
    return raw[:-1].decode("ascii")


def verify_binding(blob):
    tree = libfdt.Fdt(blob)
    node = tree.path_offset("/xboot-firmware")
    if text(tree, node, "compatible") != "xboot,uefi-arm64-v1" or text(tree, node, "payload-format") != "crc32-blob-v1":
        raise ValueError("Firmware ABI mismatch")
    data = {}
    for key in ("firmware", "payload"):
        value = bytes(tree.getprop(node, key))
        digest = bytes(tree.getprop(node, key + "-sha256"))
        if len(digest) != 32 or hashlib.sha256(value).digest() != digest:
            raise ValueError("Firmware binding SHA-256 mismatch")
        data[key] = value
    image, payload = data["firmware"], data["payload"]
    if len(image) != 4 * 1024**2 or not 64 <= len(payload) <= 4 * 1024**2:
        raise ValueError("Firmware trial extent mismatch")
    if image[56:60] != b"ARMd" or struct.unpack_from("<QQQ", image, 8) != (0x80000, len(image), 8):
        raise ValueError("Firmware Image contract mismatch")
    return {key: {"size": len(value), "sha256": hashlib.sha256(value).hexdigest()} for key, value in data.items()}


def snapshot(tree, node=0, path="", omit_working=False):
    props = {}
    prop = tree.first_property_offset(node, quiet=(libfdt.NOTFOUND,))
    while prop >= 0:
        p = tree.get_property_by_offset(prop)
        props[p.name] = bytes(p)
        prop = tree.next_property_offset(prop, quiet=(libfdt.NOTFOUND,))
    children = {}
    child = tree.first_subnode(node, quiet=(libfdt.NOTFOUND,))
    while child >= 0:
        name = tree.get_name(child)
        child_path = path + "/" + name
        if not (omit_working and child_path in (WORKING, P0)):
            children[name] = snapshot(tree, child, child_path, omit_working)
        child = tree.next_subnode(child, quiet=(libfdt.NOTFOUND,))
    return props, children


def working_control(blob):
    tree = dtb(blob)
    if tree.path_offset(WORKING, quiet=(libfdt.NOTFOUND,)) >= 0:
        raise ValueError("Baseline already has a firmware reservation")
    if tree.path_offset(P0, quiet=(libfdt.NOTFOUND,)) >= 0:
        raise ValueError("Baseline already has the trial P0 reservation")
    before = snapshot(tree)
    parent = tree.path_offset("/reserved-memory")
    if tree.getprop(parent, "#address-cells").as_uint32() != 2 or tree.getprop(parent, "#size-cells").as_uint32() != 2:
        raise ValueError("Expected two-cell reserved-memory")
    tree.resize(tree.totalsize() + 4096)
    for path, base, size, no_map in ((WORKING, 0x9F800000, 0x800000, True), (P0, 0xA1E00000, 4096, False)):
        parent = tree.path_offset("/reserved-memory")
        node = tree.add_subnode(parent, path.rsplit("/", 1)[1])
        tree.setprop(node, "reg", struct.pack(">QQ", base, size))
        if no_map:
            tree.setprop(node, "no-map", b"")
    # The early runtime importer edits this appended tree in place, before
    # relocation/malloc. Preserve its existing 64 KiB of slack. Packing here
    # would cause FDT_ERR_NOSPACE before display or USB can initialize.
    if snapshot(tree, omit_working=True) != before:
        raise ValueError("Unrelated control tree changes")
    return bytes(tree.as_bytearray())
