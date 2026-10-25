#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Bind a selector to a private initialized state file. Host files only."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import uuid

import libfdt
from bind_stores import properties
from repack_xboot import verify_fit, selector_snapshot

ROOT = Path(__file__).resolve().parents[1]


def bind(blob, metadata, partuuid, label, path, target='oneplus,instantnoodle'):
    before = verify_fit(blob, target=target)
    if str(uuid.UUID(partuuid)) != partuuid.lower():
        raise ValueError('complete GPT UUID required')
    if not re.fullmatch(r'[A-Za-z0-9_.-]{1,31}', label):
        raise ValueError('explicit bounded partition label required')
    if (len(path) >= 256 or not path.startswith('/') or
            any(not re.fullmatch(r'[A-Za-z0-9_.-]+', p) or p in ('.', '..')
                for p in path[1:].split('/'))):
        raise ValueError('canonical absolute file path required')
    identity, inode = metadata['file_id'], metadata['inode']
    if (not isinstance(identity, str) or not re.fullmatch(r'[0-9a-f]{32}', identity) or
            int(identity, 16) == 0 or type(inode) is not int or not 11 <= inode <= 0x7fffffff):
        raise ValueError('initialized file identity and inode required')
    tree = libfdt.Fdt(blob)
    if tree.path_offset('/xboot-settings', quiet=(libfdt.NOTFOUND,)) >= 0:
        raise ValueError('settings already bound; preserve and review existing binding')
    snapshot = {name: properties(tree, tree.path_offset('/' + name))
                for name in ('images', 'configurations')}
    tree.resize(len(blob) + 2048)
    tree.add_subnode(0, 'xboot-settings')
    for key, value in {'compatible': 'xboot,settings-v1', 'partuuid': partuuid.lower(),
                       'partition-label': label, 'path': path}.items():
        tree.setprop_str(tree.path_offset('/xboot-settings'), key, value)
    tree.setprop(tree.path_offset('/xboot-settings'), 'file-id', bytes.fromhex(identity))
    tree.setprop_u32(tree.path_offset('/xboot-settings'), 'inode', inode)
    tree.pack()
    result = bytes(tree.as_bytearray())
    if (verify_fit(result, target=target) != before or selector_snapshot(result) != selector_snapshot(blob) or
            snapshot != {name: properties(tree, tree.path_offset('/' + name)) for name in snapshot}):
        raise ValueError('settings binding changed fallback metadata or payloads')
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--fit', type=Path, required=True)
    p.add_argument('--fit-sha256', required=True)
    p.add_argument('--state-metadata', type=Path, required=True,
                   help='JSON from xboot-config create/show on the target filesystem')
    p.add_argument('--partuuid', required=True)
    p.add_argument('--partition-label', required=True)
    p.add_argument('--path', required=True)
    p.add_argument('--target', default='oneplus,instantnoodle')
    p.add_argument('--out', type=Path, required=True)
    args = p.parse_args()
    source = args.fit.read_bytes()
    if hashlib.sha256(source).hexdigest() != args.fit_sha256:
        raise ValueError('input SHA-256 mismatch')
    metadata = json.loads(args.state_metadata.read_text())
    result = bind(source, metadata, args.partuuid, args.partition_label, args.path, args.target)
    out = args.out.resolve()
    if not out.is_relative_to(ROOT) or out == ROOT:
        raise ValueError('new output must stay in X-Boot')
    out.mkdir(parents=True, exist_ok=False)
    (out / 'selector.itb').write_bytes(result)
    (out / 'manifest.json').write_text(json.dumps({'source_sha256': args.fit_sha256,
        'selector_sha256': hashlib.sha256(result).hexdigest(), 'partuuid': args.partuuid.lower(),
        'partition_label': args.partition_label, 'path': args.path,
        'file_id': metadata['file_id'], 'inode': metadata['inode'],
        'device_operations': False, 'fallbacks_preserved': True}, indent=2) + '\n')


if __name__ == '__main__':
    main()
