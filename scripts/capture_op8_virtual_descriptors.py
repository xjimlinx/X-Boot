#!/usr/bin/env python3
"""Read the fixed bounded EFI virtual-map descriptor record from crash mode."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import struct

from capture_op8_boot_stage import ROOT, ADDRESS, decode as decode_stage
from capture_op8_virtual_map import decode as decode_entry
from sahara_memory_debug import Sahara64, Usbfs, parse_table, usb_targets

OFFSET, SIZE, MAGIC = 1024, 1088, 0x315343454438384f


def decode(data):
    if len(data) != SIZE:
        raise ValueError('Invalid descriptor record length')
    magic, version, size, mapsize, stride, descver, valid, checksum, reserved, r1, r2 = struct.unpack_from('<QIIQQIIIIQQ', data)
    if magic != MAGIC or version != 1 or size != SIZE or reserved or r1 or r2 or valid not in (0, 1):
        raise ValueError('Invalid descriptor record header')
    tag = bytearray(data)
    tag[40:44] = bytes(4)
    h = 2166136261
    for byte in tag:
        h = ((h ^ byte) * 16777619) & 0xffffffff
    if h != checksum:
        raise ValueError('Descriptor record checksum mismatch')
    if not valid:
        return {'valid': False, 'meaning': 'Capture refused the map; original service was still called'}
    if not (0 < mapsize <= 1024 and 40 <= stride <= mapsize and stride % 8 == 0 and mapsize % stride == 0 and descver == 1):
        raise ValueError('Invalid EFI descriptor bounds')
    if any(data[64+mapsize:]):
        raise ValueError('Unexpected nonzero descriptor padding')
    rows = []
    for offset in range(0, mapsize, stride):
        typ, phys, virt, pages, attr = struct.unpack_from('<I4xQQQQ', data, 64+offset)
        if not pages or phys & 4095 or virt & 4095 or pages > (0xffffffffffffffff-phys)//4096:
            raise ValueError('Invalid EFI descriptor range')
        rows.append({'type': typ, 'physical_start': f'0x{phys:016x}', 'virtual_start': f'0x{virt:016x}',
                     'pages': pages, 'attributes': f'0x{attr:016x}',
                     'contains_marker': phys <= ADDRESS < phys + pages*4096})
    return {'valid': True, 'descriptor_size': stride, 'descriptors': rows,
            'scope': 'SetVirtualAddressMap input; does not establish successful return'}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--resume', required=True, type=Path)
    ap.add_argument('--stage', required=True, type=Path)
    ap.add_argument('--entry', required=True, type=Path)
    ap.add_argument('--output', required=True, type=Path)
    args = ap.parse_args()
    os.umask(0o077)
    resume, stage, entry, out = (p.resolve() for p in (args.resume, args.stage, args.entry, args.output))
    if any(not p.is_relative_to(ROOT/'artifacts') for p in (resume, stage, entry, out)) or out.exists():
        raise ValueError('Need private artifacts and new output')
    if any(p.parent != resume.parent for p in (stage, entry, out)):
        raise ValueError('Artifacts must belong to the same trial')
    if decode_stage(stage.read_bytes())['stage'] != 6 or not decode_entry(entry.read_bytes())['observed']:
        raise ValueError('Require verified EBS and virtual-map entry')
    state = json.loads((resume/'session.private.json').read_text())
    table = (resume/'table.bin').read_bytes()
    targets = usb_targets()
    if len(targets) != 1 or targets[0][0] != state['usb_identity'] or hashlib.sha256(table).hexdigest() != state['table_sha256']:
        raise ValueError('Crash session changed')
    start = ADDRESS + OFFSET
    if not any(r['file']=='DDRCS0_0.BIN' and r['address'] <= start and start+SIZE <= r['address']+r['length'] for r in parse_table(table)):
        raise ValueError('Descriptor record outside bounded DDR map')
    transport = Usbfs(targets[0][1])
    try:
        data = Sahara64(transport).memory(start, SIZE)
    finally:
        transport.close()
    result = decode(data)
    fd = os.open(out, os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_CLOEXEC, 0o600)
    try:
        view = memoryview(data)
        while view:
            n = os.write(fd, view)
            if n <= 0:
                raise IOError('Short descriptor write')
            view = view[n:]
        os.fsync(fd)
    finally:
        os.close(fd)
    print(json.dumps(result))


if __name__ == '__main__':
    main()
