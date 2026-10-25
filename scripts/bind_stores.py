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
import re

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
    normalized, identities, labels = {}, set(), {}
    for role, value in bindings.items():
        value = {'partuuid': value} if isinstance(value, str) else dict(value)
        if set(value) not in ({'partuuid'}, {'partuuid', 'partition-label', 'path'}):
            raise ValueError('use raw UUID or UUID + partition-label + path')
        partuuid = value['partuuid']
        if not isinstance(partuuid, str) or str(uuid.UUID(partuuid)) != partuuid.lower():
            raise ValueError("expected a complete canonical GPT UUID")
        value['partuuid'] = partuuid.lower()
        path = value.get('path')
        label = value.get('partition-label', 'xboot_' + role)
        if path is not None:
            if (not isinstance(path, str) or len(path) >= 256 or not path.startswith('/') or
                    any(p in ('', '.', '..') or not re.fullmatch(r'[A-Za-z0-9_.-]+', p)
                        for p in path[1:].split('/'))):
                raise ValueError('expected a canonical absolute FIT file path')
            if not isinstance(label, str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,31}', label):
                raise ValueError('expected an explicit bounded GPT partition label')
        identity = (value['partuuid'], path)
        if identity in identities:
            raise ValueError('OS stores must reference distinct images')
        if value['partuuid'] in labels and labels[value['partuuid']] != label:
            raise ValueError('one UUID cannot have conflicting partition labels')
        identities.add(identity); labels[value['partuuid']] = label
        normalized[role] = value
    tree = libfdt.Fdt(blob)
    if tree.path_offset("/xboot-stores", quiet=(libfdt.NOTFOUND,)) >= 0:
        raise ValueError("selector already has store bindings; preserve and review it")
    before = {name: properties(tree, tree.path_offset('/' + name))
              for name in ("images", "configurations")}
    tree.resize(len(blob) + 4096)
    tree.add_subnode(0, "xboot-stores")
    for role, value in normalized.items():
        stores = tree.path_offset("/xboot-stores")
        node = tree.add_subnode(stores, role)
        for key, item in value.items():
            node = tree.path_offset('/xboot-stores/' + role)
            tree.setprop_str(node, key, item)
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
    parser.add_argument("--android-path")
    parser.add_argument("--android-partition-label")
    parser.add_argument("--linux-path")
    parser.add_argument("--linux-partition-label")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    blob = args.fit.read_bytes()
    if hashlib.sha256(blob).hexdigest() != args.fit_sha256:
        raise ValueError("selector input SHA-256 mismatch")
    bindings = {name: value for name, value in
                (("android", args.android_partuuid), ("linux", args.linux_partuuid)) if value}
    for role in ('android', 'linux'):
        path, label = getattr(args, role + '_path'), getattr(args, role + '_partition_label')
        if path or label:
            if role not in bindings or not path or not label:
                raise ValueError('file binding requires UUID, path and partition label')
            bindings[role] = {'partuuid': bindings[role], 'partition-label': label, 'path': path}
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
