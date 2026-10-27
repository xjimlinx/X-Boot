#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Publish one new private Linux boot asset over an already authenticated SSH master."""
import argparse
import hashlib
import json
from pathlib import Path
import shlex
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image', type=Path, required=True)
    parser.add_argument('--sha256', required=True)
    parser.add_argument('--connection', type=Path, required=True)
    parser.add_argument('--preflight', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    source = args.image.resolve()
    with source.open('rb') as stream:
        actual = hashlib.file_digest(stream, 'sha256').hexdigest()
    if actual != args.sha256:
        raise ValueError('Pinned host input changed')
    connection = json.loads(args.connection.read_text())
    if connection['host'] != 'root@172.16.42.1' or not connection['socket'].startswith('/tmp/op8-winpe-ssh-'):
        raise ValueError('Use the verified USB SSH master')
    preflight = json.loads(args.preflight.read_text())['store']
    name = 'windows-winpe-fat-' + actual[:16] + '.img'
    output = args.output.resolve()
    if not output.is_relative_to(ROOT / 'artifacts') or output.exists():
        raise ValueError('Choose a new private output file')
    code = (ROOT / 'scripts/boot_asset_store.py').read_text()
    code += '\nremote_main(' + ','.join(map(repr, (name, source.stat().st_size, actual, preflight['device'], preflight['inode']))) + ')\n'
    command = ['ssh', '-S', connection['socket'], '-o', 'BatchMode=yes', connection['host'], 'python3 -c ' + shlex.quote(code)]
    with source.open('rb') as stream:
        result = subprocess.run(command, stdin=stream, capture_output=True, text=True, timeout=240)
    output.write_text(result.stdout + result.stderr)
    result.check_returncode()
    print(result.stdout)


if __name__ == '__main__':
    main()
