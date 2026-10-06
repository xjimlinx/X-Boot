#!/usr/bin/env python3
"""Validate both saved OP8 GPT copies and prepare the authorized 50/50 layout.

This module never accesses a device. All offsets are 4096-byte logical LBAs.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import struct
import uuid
import zlib

SECTOR = 4096
ROOT = Path(__file__).resolve().parents[1]
LINUX_TYPE = uuid.UUID('0fc63daf-8483-4772-8e79-3d69d8477de4').bytes_le


def parse_copy(blob, region_lba):
    header_offset = SECTOR if region_lba == 0 else len(blob) - SECTOR
    if len(blob) % SECTOR or len(blob) < 2 * SECTOR:
        raise ValueError('GPT region must contain whole sectors')
    header = blob[header_offset:header_offset + SECTOR]
    if header[:8] != b'EFI PART':
        raise ValueError('Missing GPT signature')
    revision, length, crc, reserved = struct.unpack_from('<4I', header, 8)
    if revision != 0x10000 or not 92 <= length <= SECTOR or reserved:
        raise ValueError('Unsupported GPT header')
    check = bytearray(header[:length])
    struct.pack_into('<I', check, 16, 0)
    if zlib.crc32(check) != crc:
        raise ValueError('GPT header CRC mismatch')
    current, other, first, last = struct.unpack_from('<4Q', header, 24)
    table_lba, count, size, table_crc = struct.unpack_from('<Q3I', header, 72)
    if current != region_lba + header_offset // SECTOR or count != 32 or size != 128:
        raise ValueError('Unexpected OP8 GPT geometry')
    table_offset = (table_lba - region_lba) * SECTOR
    if table_offset < 0 or table_offset + count * size > len(blob):
        raise ValueError('GPT entries outside saved region')
    table = blob[table_offset:table_offset + count * size]
    if zlib.crc32(table) != table_crc:
        raise ValueError('GPT entry CRC mismatch')
    entries = []
    for i in range(count):
        raw = table[i * size:(i + 1) * size]
        if not any(raw[:16]):
            if any(raw):
                raise ValueError('Nonempty unused GPT entry')
            continue
        start, end, attrs = struct.unpack_from('<3Q', raw, 32)
        if not first <= start <= end <= last:
            raise ValueError('GPT partition outside usable region')
        name = raw[56:128].decode('utf-16le').split('\0', 1)[0]
        entries.append(dict(index=i + 1, name=name, start_lba=start, end_lba=end,
                            bytes=(end - start + 1) * SECTOR,
                            partuuid=str(uuid.UUID(bytes_le=raw[16:32])), attributes=attrs))
    ordered = sorted(entries, key=lambda e: e['start_lba'])
    if any(a['end_lba'] >= b['start_lba'] for a, b in zip(ordered, ordered[1:])):
        raise ValueError('GPT partitions overlap')
    return dict(header_offset=header_offset, table_offset=table_offset, header_length=length,
                current_lba=current, backup_lba=other, first_usable_lba=first,
                last_usable_lba=last, disk_guid=header[56:72], table=table, entries=entries)


def validate_pair(primary, backup, backup_region_lba):
    p, b = parse_copy(primary, 0), parse_copy(backup, backup_region_lba)
    if p['current_lba'] != b['backup_lba'] or p['backup_lba'] != b['current_lba']:
        raise ValueError('GPT copies do not point to each other')
    for key in ('first_usable_lba', 'last_usable_lba', 'disk_guid', 'table'):
        if p[key] != b[key]:
            raise ValueError('GPT copies disagree: ' + key)
    return p, b


def patch_copy(blob, parsed, table):
    out = bytearray(blob)
    off = parsed['table_offset']
    out[off:off + len(table)] = table
    head = parsed['header_offset']
    struct.pack_into('<I', out, head + 88, zlib.crc32(table))
    struct.pack_into('<I', out, head + 16, 0)
    crc = zlib.crc32(out[head:head + parsed['header_length']])
    struct.pack_into('<I', out, head + 16, crc)
    return bytes(out)


def prepare_half(primary, backup, backup_lba, linux_uuid):
    p, b = validate_pair(primary, backup, backup_lba)
    existing = p['entries']
    if len(existing) != 23 or existing[-1]['index'] != 23 or existing[-1]['name'] != 'userdata':
        raise ValueError('Expected original 23-entry layout with userdata last')
    old = existing[-1]
    if old['start_lba'] != 4133800 or old['end_lba'] != 61753338:
        raise ValueError('Layout differs from reviewed current-board geometry')
    alignment = 1048576 // SECTOR
    end = (old['end_lba'] + 1) // alignment * alignment - 1
    split = ((old['start_lba'] + end + 1) // 2 + alignment // 2) // alignment * alignment
    table = bytearray(p['table'])
    struct.pack_into('<Q', table, 22 * 128 + 40, split - 1)
    linux = LINUX_TYPE + uuid.UUID(linux_uuid).bytes_le + struct.pack('<3Q', split, end, 0)
    linux += 'linux_root'.encode('utf-16le').ljust(72, b'\0')
    table[23 * 128:24 * 128] = linux
    # Preserve every byte of all other partition entries and userdata identity.
    if table[:22 * 128] != p['table'][:22 * 128] or table[24 * 128:] != p['table'][24 * 128:]:
        raise ValueError('Unrelated GPT entries changed')
    new_primary = patch_copy(primary, p, table)
    new_backup = patch_copy(backup, b, table)
    np, nb = validate_pair(new_primary, new_backup, backup_lba)
    a, l = np['entries'][-2:]
    if abs(a['bytes'] - l['bytes']) > 1048576:
        raise ValueError('50/50 geometry exceeds alignment tolerance')
    plan = dict(serial=os.environ.get('OP8_SERIAL', ''), logical_sector_bytes=SECTOR,
                disk_bytes=(p['backup_lba'] + 1) * SECTOR,
                backup_region_lba=backup_lba, old_userdata=old,
                userdata=a, linux_root=l, preserved_other_entries=22,
                unused_tail_bytes=(old['end_lba'] - end) * SECTOR,
                user_authorization='2026-10-04: 对半55开, in response to repartition/data-clear question',
                writes_performed=False)
    for name, data in [('old_primary', primary), ('old_backup', backup),
                       ('new_primary', new_primary), ('new_backup', new_backup)]:
        plan[name + '_sha256'] = hashlib.sha256(data).hexdigest()
    return new_primary, new_backup, plan


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, default=ROOT / 'artifacts/device-trial-20261004/partition-layout')
    parser.add_argument('--output', type=Path, default=ROOT / 'artifacts/dualboot-half')
    parser.add_argument('--linux-uuid', default='61761b39-dd93-4ef7-b5f4-4efbcd9e38e7')
    args = parser.parse_args()
    if not args.output.resolve().is_relative_to(ROOT):
        raise ValueError('Outputs must stay inside X-Boot')
    primary = (args.input / 'primary-gpt.bin').read_bytes()
    backup = (args.input / 'backup-gpt.bin').read_bytes()
    verified = json.loads((args.input / 'gpt-verified.json').read_text())
    backup_lba = verified['disk_bytes'] // SECTOR - len(backup) // SECTOR
    np, nb, plan = prepare_half(primary, backup, backup_lba, args.linux_uuid)
    args.output.mkdir(parents=True, exist_ok=True)
    for name, data in [('original-primary.bin', primary), ('original-backup.bin', backup),
                       ('new-primary.bin', np), ('new-backup.bin', nb)]:
        (args.output / name).write_bytes(data)
    (args.output / 'plan.json').write_text(json.dumps(plan, indent=2) + '\n')
    print(json.dumps({'userdata_gib': plan['userdata']['bytes'] / 2**30,
                      'linux_gib': plan['linux_root']['bytes'] / 2**30,
                      'linux_uuid': args.linux_uuid, 'device_writes': False}))


if __name__ == '__main__':
    main()
