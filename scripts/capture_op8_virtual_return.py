#!/usr/bin/env python3
"""Read the fixed virtual-map return marker from the current crash session."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import struct

from capture_op8_boot_stage import ROOT, ADDRESS, decode as decode_stage
from capture_op8_virtual_map import decode as decode_entry
from capture_op8_virtual_descriptors import decode as decode_descriptors
from sahara_memory_debug import Sahara64, Usbfs, parse_table, usb_targets

OFFSET, SIZE, MAGIC = 2304, 32, 0x315445524138384f


def decode(data):
    if len(data) != SIZE:
        raise ValueError('Invalid return marker length')
    if data == bytes(SIZE):
        return {'observed': False, 'meaning': 'No valid return marker; not proof of where the failure occurred'}
    magic, version, size, status, checksum, reserved = struct.unpack('<QIIQII', data)
    if magic != MAGIC or version != 1 or size != SIZE or reserved:
        raise ValueError('Invalid return marker header')
    tag = bytearray(data)
    tag[24:28] = bytes(4)
    h = 2166136261
    for byte in tag:
        h = ((h ^ byte) * 16777619) & 0xffffffff
    if checksum != h:
        raise ValueError('Return marker checksum mismatch')
    return {'observed': True, 'status': f'0x{status:016x}', 'success': status == 0,
            'meaning': 'Original SetVirtualAddressMap returned and the marker write completed'}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--resume', required=True, type=Path)
    ap.add_argument('--stage', required=True, type=Path)
    ap.add_argument('--entry', required=True, type=Path)
    ap.add_argument('--descriptors', required=True, type=Path)
    ap.add_argument('--output', required=True, type=Path)
    args = ap.parse_args()
    os.umask(0o077)
    resume, stage, entry, descriptors, out = (p.resolve() for p in (args.resume,args.stage,args.entry,args.descriptors,args.output))
    if any(not p.is_relative_to(ROOT/'artifacts') for p in (resume,stage,entry,descriptors,out)) or out.exists():
        raise ValueError('Need private artifacts and new output')
    if any(p.parent != resume.parent for p in (stage,entry,descriptors,out)):
        raise ValueError('Artifacts must belong to the same trial')
    parsed = decode_descriptors(descriptors.read_bytes())
    if (decode_stage(stage.read_bytes())['stage'] != 6 or not decode_entry(entry.read_bytes())['observed'] or
        not parsed['valid'] or sum(x['contains_marker'] for x in parsed['descriptors']) != 1):
        raise ValueError('Require verified EBS, entry and unique marker mapping')
    state = json.loads((resume/'session.private.json').read_text())
    table = (resume/'table.bin').read_bytes()
    targets = usb_targets()
    if len(targets) != 1 or targets[0][0] != state['usb_identity'] or hashlib.sha256(table).hexdigest() != state['table_sha256']:
        raise ValueError('Crash session changed')
    start = ADDRESS + OFFSET
    if not any(r['file']=='DDRCS0_0.BIN' and r['address'] <= start and start+SIZE <= r['address']+r['length'] for r in parse_table(table)):
        raise ValueError('Return marker outside bounded DDR map')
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
                raise IOError('Short return-marker write')
            view = view[n:]
        os.fsync(fd)
    finally:
        os.close(fd)
    print(json.dumps(result))


if __name__ == '__main__':
    main()
