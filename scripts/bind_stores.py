#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Bind an existing OP8 selector FIT to independent stores, entirely offline.

Produces a FIT, not a flashable boot.img. Never reads a device or writes GPT.
"""
import argparse
import hashlib
import json
from pathlib import Path
import uuid

import libfdt
from repack_xboot import verify_fit, subnodes

ROOT = Path(__file__).resolve().parents[1]


def properties(tree, parent):
    result = {}
    prop = tree.first_property_offset(parent, quiet=(libfdt.NOTFOUND,))
    while prop >= 0:
        value = tree.get_property_by_offset(prop)
        result[value.name] = bytes(value)
        prop = tree.next_property_offset(prop, quiet=(libfdt.NOTFOUND,))
    return result, {tree.get_name(node): properties(tree, node) for node in subnodes(tree, parent)}


def bind(blob, bindings):
    entries = verify_fit(blob)
    if not bindings or set(bindings) - entries.keys():
        raise ValueError("bind only existing android/linux fallback entries")
    for value in bindings.values():
        if not isinstance(value, str) or str(uuid.UUID(value)) != value.lower():
            raise ValueError("expected a complete canonical GPT UUID")
    if len(set(v.lower() for v in bindings.values())) != len(bindings):
        raise ValueError("OS stores must have distinct UUIDs")
    tree = libfdt.Fdt(blob)
    if tree.path_offset("/xboot-stores", quiet=(libfdt.NOTFOUND,)) >= 0:
        raise ValueError("selector already has store bindings; preserve and review it")
    before = {name: properties(tree, tree.path_offset('/' + name))
              for name in ("images", "configurations")}
    tree.resize(len(blob) + 4096)
    tree.add_subnode(0, "xboot-stores")
    for role, value in bindings.items():
        stores = tree.path_offset("/xboot-stores")
        node = tree.add_subnode(stores, role)
        tree.setprop_str(node, "partuuid", value.lower())
    tree.pack()
    output = bytes(tree.as_bytearray())
    if verify_fit(output) != entries or before != {
            name: properties(tree, tree.path_offset('/' + name)) for name in before}:
        raise ValueError("binding changed fallback images or configuration")
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fit", type=Path, required=True)
    parser.add_argument("--fit-sha256", required=True)
    parser.add_argument("--android-partuuid")
    parser.add_argument("--linux-partuuid")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    blob = args.fit.read_bytes()
    if hashlib.sha256(blob).hexdigest() != args.fit_sha256:
        raise ValueError("selector input SHA-256 mismatch")
    bindings = {name: value for name, value in
                (("android", args.android_partuuid), ("linux", args.linux_partuuid)) if value}
    result = bind(blob, bindings)
    out = args.out.resolve()
    if not out.is_relative_to(ROOT) or out == ROOT:
        raise ValueError("output must stay inside X-Boot")
    out.mkdir(parents=True, exist_ok=False)
    (out / "selector.itb").write_bytes(result)
    manifest = {"input_sha256": args.fit_sha256, "bindings": bindings,
                "output_sha256": hashlib.sha256(result).hexdigest(),
                "fallback_payloads_unchanged": True, "device_operations": False,
                "format": "selector FIT only; not a boot.img or GPT migration"}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
