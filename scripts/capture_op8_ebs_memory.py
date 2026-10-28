#!/usr/bin/env python3
"""Read the fixed EFI memory-summary record from the current crash session."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import struct

from capture_op8_boot_stage import ROOT, ADDRESS, decode as decode_stage
from sahara_memory_debug import Sahara64, Usbfs, parse_table, usb_targets

OFFSET, SIZE, MAGIC = 2560, 320, 0x3150414d5342384f


def decode(data):
    if len(data) != SIZE:
        raise ValueError('Invalid EBS summary length')
    magic, version, size, status, supplied, observed, mapbytes, stride = struct.unpack_from('<QII5Q', data)
    checksum, reserved = struct.unpack_from('<II', data, 312)
    tag = bytearray(data)
    tag[312:316] = bytes(4)
    h = 2166136261
    for byte in tag:
        h = ((h ^ byte) * 16777619) & 0xffffffff
    if magic != MAGIC or version != 1 or size != SIZE or reserved or checksum != h:
        raise ValueError('Invalid EBS summary record or checksum')
    pages = struct.unpack_from('<16Q', data, 56)
    high = struct.unpack_from('<16Q', data, 184)
    valid = status == 0 and supplied == observed and 40 <= stride <= mapbytes <= 32768 and mapbytes % stride == 0
    return {'valid': valid, 'status': f'0x{status:016x}', 'map_key_matches': supplied == observed,
            'map_bytes': mapbytes, 'descriptor_bytes': stride, 'pages_by_efi_type': pages,
            'high_pages_by_efi_type': high,
            'meaning': 'Snapshot immediately before ExitBootServices; high counts cover descriptors starting at or above 4 GiB'}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--resume', required=True, type=Path)
    ap.add_argument('--stage', required=True, type=Path)
    ap.add_argument('--output', required=True, type=Path)
    args = ap.parse_args()
    os.umask(0o077)
    resume, stage, out = (p.resolve() for p in (args.resume, args.stage, args.output))
    if any(not p.is_relative_to(ROOT / 'artifacts') for p in (resume, stage, out)) or out.exists():
        raise ValueError('Need private artifacts and new output')
    if stage.parent != resume.parent or out.parent != resume.parent or decode_stage(stage.read_bytes())['stage'] != 6:
        raise ValueError('Require a same-trial successful EBS record')
    state = json.loads((resume / 'session.private.json').read_text())
    table = (resume / 'table.bin').read_bytes()
    targets = usb_targets()
    if len(targets) != 1 or targets[0][0] != state['usb_identity'] or hashlib.sha256(table).hexdigest() != state['table_sha256']:
        raise ValueError('Crash session changed')
    start = ADDRESS + OFFSET
    if not any(r['file'] == 'DDRCS0_0.BIN' and r['address'] <= start and start + SIZE <= r['address'] + r['length'] for r in parse_table(table)):
        raise ValueError('Summary outside bounded DDR map')
    transport = Usbfs(targets[0][1])
    try:
        data = Sahara64(transport).memory(start, SIZE)
    finally:
        transport.close()
    result = decode(data)
    fd = os.open(out, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_CLOEXEC, 0o600)
    try:
        view = memoryview(data)
        while view:
            n = os.write(fd, view)
            if n <= 0:
                raise IOError('Short summary write')
            view = view[n:]
        os.fsync(fd)
    finally:
        os.close(fd)
    print(json.dumps(result))


if __name__ == '__main__':
    main()
