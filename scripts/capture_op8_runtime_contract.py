#!/usr/bin/env python3
"""Read the fixed pre-EBS runtime contract from the active crash session."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import struct

from capture_op8_boot_stage import ROOT, ADDRESS, decode as decode_stage
from sahara_memory_debug import Sahara64, Usbfs, parse_table, usb_targets

OFFSET, SIZE, MAGIC = 160, 248, 0x315452384f
NAMES = ('get_time', 'set_time', 'reset_system', 'get_variable', 'set_variable',
         'set_virtual_address_map', 'convert_pointer', 'query_variable_info',
         'get_wakeup_time', 'set_wakeup_time', 'get_next_high_monotonic_count',
         'get_next_variable_name', 'update_capsule', 'query_capsule_capabilities')


def decode(data):
    if len(data) not in (152, SIZE):
        raise ValueError('Invalid runtime contract length')
    magic, version, size = struct.unpack_from('<QII', data)
    count = 8 if (version, size) == (1, 152) else 14 if (version, size) == (2, SIZE) else 0
    if magic != MAGIC or not count or len(data) < size:
        raise ValueError('Invalid runtime contract header')
    data = data[:size]
    _, _, _, *items = struct.unpack(f'<QII{count}Q{count}I{count}I2I', data)
    pointers, types, attrs = items[:count], items[count:2*count], items[2*count:3*count]
    checksum, reserved = items[3*count:]
    if reserved or any(a not in (0, 1) for a in attrs):
        raise ValueError('Invalid runtime contract')
    tag = bytearray(data)
    tag[size - 8:size - 4] = bytes(4)
    h = 2166136261
    for byte in tag:
        h = ((h ^ byte) * 16777619) & 0xffffffff
    if checksum != h:
        raise ValueError('Invalid runtime contract checksum')
    return {'scope': 'pre-EBS snapshot only; no evidence of later OS calls',
            'services': {name: {'pointer': f'{pointer:016X}', 'memory_type': typ,
                                'runtime_attribute': bool(attr)}
                         for name, pointer, typ, attr in zip(NAMES, pointers, types, attrs)}}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--resume', required=True, type=Path)
    ap.add_argument('--stage', required=True, type=Path)
    ap.add_argument('--output', required=True, type=Path)
    args = ap.parse_args()
    os.umask(0o077)
    resume, stage, out = args.resume.resolve(), args.stage.resolve(), args.output.resolve()
    if any(not p.is_relative_to(ROOT / 'artifacts') for p in (resume, stage, out)) or out.exists():
        raise ValueError('Need private artifacts and a new output')
    if stage.parent != resume.parent or out.parent != resume.parent:
        raise ValueError('All artifacts must belong to one trial')
    if decode_stage(stage.read_bytes())['stage'] != 6:
        raise ValueError('Require verified EBS success')
    state = json.loads((resume / 'session.private.json').read_text())
    table = (resume / 'table.bin').read_bytes()
    targets = usb_targets()
    if len(targets) != 1 or targets[0][0] != state['usb_identity'] or hashlib.sha256(table).hexdigest() != state['table_sha256']:
        raise ValueError('Crash session changed')
    start = ADDRESS + OFFSET
    if not any(r['file'] == 'DDRCS0_0.BIN' and r['address'] <= start and start + SIZE <= r['address'] + r['length'] for r in parse_table(table)):
        raise ValueError('Contract is outside bounded DDR map')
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
                raise IOError('Short write')
            view = view[n:]
        os.fsync(fd)
    finally:
        os.close(fd)
    print(json.dumps(result))


if __name__ == '__main__':
    main()
