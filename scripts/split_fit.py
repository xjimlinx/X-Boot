#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Export independently maintainable, self-contained FIT images without devices."""
import argparse
import hashlib
import json
from pathlib import Path

import libfdt
from repack_xboot import verify_fit, subnodes, string
from bind_stores import properties

ROOT = Path(__file__).resolve().parents[1]


def split(blob, role, target='oneplus,instantnoodle', append_args=''):
    before = verify_fit(blob, target=target)
    if role not in before:
        raise ValueError('unsupported OS role')
    f = libfdt.Fdt(blob)
    conf = f.path_offset('/configurations/' + role)
    refs = {string(f, conf, name) for name in ('kernel', 'ramdisk', 'fdt')}
    snapshots = {name: properties(f, f.path_offset('/images/' + name)) for name in refs}
    configuration = properties(f, conf)
    remove = [f.get_name(n) for n in subnodes(f, f.path_offset('/images'))
              if f.get_name(n) not in refs]
    for name in remove:
        f.del_node(f.path_offset('/images/' + name))
    remove = [f.get_name(n) for n in subnodes(f, f.path_offset('/configurations'))
              if f.get_name(n) != role]
    for name in remove:
        f.del_node(f.path_offset('/configurations/' + name))
    stores = f.path_offset('/xboot-stores', quiet=(libfdt.NOTFOUND,))
    if stores >= 0:
        f.del_node(stores)
    f.resize(f.totalsize() + 4096)
    f.setprop_str(f.path_offset('/configurations'), 'default', role)
    conf = f.path_offset('/configurations/' + role)
    if append_args:
        if any(ord(c) < 32 or ord(c) > 126 for c in append_args):
            raise ValueError('test arguments must be printable ASCII')
        f.setprop_str(conf, 'xboot,bootargs', string(f, conf, 'xboot,bootargs') + ' ' + append_args)
    for name, snapshot in snapshots.items():
        if properties(f, f.path_offset('/images/' + name)) != snapshot:
            raise ValueError('image properties changed during export')
    if not append_args and properties(f, conf) != configuration:
        raise ValueError('configuration changed during export')
    f.pack()
    output = bytes(f.as_bytearray())
    after = verify_fit(output, target=target, roles=(role,))
    if after[role]['payloads'] != before[role]['payloads']:
        raise ValueError('payload contents changed')
    return output


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--fit', type=Path, required=True)
    p.add_argument('--fit-sha256', required=True)
    p.add_argument('--target', default='oneplus,instantnoodle')
    p.add_argument('--out', type=Path, required=True)
    args = p.parse_args()
    data = args.fit.read_bytes()
    sha = lambda b: hashlib.sha256(b).hexdigest()
    if sha(data) != args.fit_sha256:
        raise ValueError('input SHA-256 mismatch')
    images = {role: split(data, role, args.target) for role in ('android', 'linux')}
    out = args.out.resolve()
    if not out.is_relative_to(ROOT) or out == ROOT:
        raise ValueError('output must stay inside X-Boot')
    out.mkdir(parents=True, exist_ok=False)
    records = {}
    for role, blob in images.items():
        (out / (role + '.itb')).write_bytes(blob)
        records[role] = {'bytes': len(blob), 'sha256': sha(blob)}
    (out / 'manifest.json').write_text(json.dumps({'target': args.target,
        'input_sha256': args.fit_sha256, 'images': records,
        'payloads_preserved': True, 'device_operations': False}, indent=2) + '\n')
    print(json.dumps(records, indent=2))


if __name__ == '__main__':
    main()
