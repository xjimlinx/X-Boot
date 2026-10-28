#!/usr/bin/env python3
"""Compare a verified OP8 runtime snapshot with a QEMU manifest.

The comparison is descriptive: it does not establish which services Windows
calls, whether their implementations work, or whether a difference is causal.
"""
import argparse
import json
from pathlib import Path
import re

from capture_op8_runtime_contract import NAMES, ROOT, decode

LINE = re.compile(r'^([a-z_]+) ptr=([0-9A-F]{16}) type=([0-9A-F]{16}) runtime=([0-9A-F]{16})$')


def compare(record, manifest):
    if manifest.get('scope') != 'QEMU only; no WinPE started in this run':
        raise ValueError('Expected QEMU runtime-contract manifest')
    samples = manifest.get('samples')
    if not isinstance(samples, list) or len(samples) != len(NAMES):
        raise ValueError('Incomplete QEMU sample')
    baseline = {}
    for line in samples:
        match = LINE.fullmatch(line)
        if match is None:
            raise ValueError('Malformed QEMU sample')
        name, ptr, typ, attr = match.groups()
        if name not in NAMES or name in baseline or int(attr, 16) not in (0, 1):
            raise ValueError('Invalid or duplicate QEMU service')
        baseline[name] = {'pointer': ptr, 'memory_type': int(typ, 16), 'runtime_attribute': bool(int(attr, 16))}
    op8 = decode(record)['services']
    if set(op8) != set(NAMES):
        raise ValueError('OP8 snapshot predates the full 14-service audit')
    differences = []
    for name in NAMES:
        a, b = op8[name], baseline[name]
        differences.append({'service': name,
                            'op8_type': a['memory_type'], 'op8_runtime': a['runtime_attribute'],
                            'qemu_type': b['memory_type'], 'qemu_runtime': b['runtime_attribute'],
                            'same_lifetime_class': (a['memory_type'], a['runtime_attribute']) ==
                                                   (b['memory_type'], b['runtime_attribute']),
                            'op8_pointer_null': int(a['pointer'], 16) == 0,
                            'qemu_pointer_null': int(b['pointer'], 16) == 0})
    return {'scope': 'pre-EBS types and attributes only; not service functionality or OS-call trace',
            'qemu_firmware_sha256': manifest.get('qemu_code_sha256'), 'services': differences}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--record', type=Path, required=True)
    ap.add_argument('--qemu-manifest', type=Path, required=True)
    args = ap.parse_args()
    record = args.record.resolve()
    if not record.is_relative_to(ROOT / 'artifacts'):
        raise ValueError('OP8 snapshot must remain in private artifacts')
    manifest = json.loads(args.qemu_manifest.read_text())
    print(json.dumps(compare(record.read_bytes(), manifest), indent=2))


if __name__ == '__main__':
    main()
