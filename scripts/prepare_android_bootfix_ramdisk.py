#!/usr/bin/env python3
"""Append one early sound-trigger property; retain all other CPIO bytes.

Host-only. No kernel/U-Boot build, device contact, mount or sibling writes.
"""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import posixpath
import subprocess

from formats import align, newc_entries

ROOT = Path(__file__).resolve().parents[1]
TARGET = 'system/etc/ramdisk/build.prop'
SOUND_PROPERTY = b'ro.hardware.sound_trigger.primary=xboot_silent\n'
PRIMARY_PROPERTY = b'ro.hardware.audio.primary=default'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def append_property(raw):
    entries = list(newc_entries(raw))
    before, cursor = [], 0
    for name, fields, payload in entries:
        data_start = align(cursor + 110 + fields[11])
        end = align(data_start + fields[6])
        before.append((name, fields, payload, cursor, data_start, end))
        cursor = end
    selected = [e for e in before if posixpath.normpath(e[0]) == TARGET]
    if len(selected) != 1:
        raise ValueError('Expected exactly one existing diagnostic build.prop')
    name, fields, payload, start, data_start, end = selected[0]
    if fields[1] & 0o170000 != 0o100000 or fields[4] != 1:
        raise ValueError('Property entry must be regular, without hard links')
    lines = [line.strip() for line in payload.splitlines()
             if line.strip() and not line.lstrip().startswith(b'#')]
    if lines.count(PRIMARY_PROPERTY) != 1:
        raise ValueError('Existing silent primary selection is not exact')
    if any(line.split(b'=', 1)[0].strip() == b'ro.hardware.sound_trigger.primary'
           for line in lines):
        raise ValueError('Do not overwrite an existing sound-trigger selection')
    addition = (b'' if payload.endswith(b'\n') else b'\n') + SOUND_PROPERTY
    updated_payload = payload + addition
    header = bytearray(raw[start:data_start])
    # c_filesize is the only changed metadata field; preserve raw header/name padding.
    header[54:62] = f'{len(updated_payload):08x}'.encode()
    updated_entry = bytes(header) + updated_payload
    updated_entry += bytes(align(data_start + len(updated_payload))
                           - data_start - len(updated_payload))
    result = raw[:start] + updated_entry + raw[end:]
    after = list(newc_entries(result))
    if len(after) != len(entries):
        raise ValueError('CPIO entry count changed')
    pos = 0
    unchanged_chunks = 0
    for old, new in zip(before, after):
        old_name, old_fields, old_data, old_start, _, old_end = old
        new_name, new_fields, new_data = new
        new_start = pos
        new_data_start = align(pos + 110 + new_fields[11])
        new_end = align(new_data_start + new_fields[6])
        if old_name != new_name:
            raise ValueError('CPIO order/name changed')
        if posixpath.normpath(old_name) == TARGET:
            expected_fields = old_fields.copy()
            expected_fields[6] = len(updated_payload)
            if new_fields != expected_fields or new_data != updated_payload:
                raise ValueError('Unexpected property-entry modification')
            old_header = bytearray(raw[old_start:old_start + 110])
            new_header = bytearray(result[new_start:new_start + 110])
            old_header[54:62] = new_header[54:62]
            if old_header != new_header:
                raise ValueError('Other raw metadata bytes changed')
        elif result[new_start:new_end] != raw[old_start:old_end]:
            raise ValueError('Untouched CPIO entry bytes changed: ' + old_name)
        else:
            unchanged_chunks += 1
        pos = new_end
    if result[pos:] != raw[cursor:]:
        raise ValueError('Original archive tail changed')
    return result, {'entry_count': len(entries),
                    'untouched_raw_entry_chunks': unchanged_chunks,
                    'only_modified_entry': TARGET,
                    'only_modified_metadata_field': 'c_filesize',
                    'original_property_payload_preserved_as_prefix': True,
                    'original_archive_tail_preserved': True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', type=Path, default=ROOT / 'configs/local-op8-dualboot.json')
    parser.add_argument('--output', type=Path, default=ROOT / 'artifacts/android-bootfix')
    parser.add_argument('--output-profile', type=Path,
                        default=ROOT / 'configs/local-op8-dualboot-bootfix.json')
    args = parser.parse_args()
    out, output_profile = args.output.resolve(), args.output_profile.resolve()
    if not out.is_relative_to(ROOT / 'artifacts') or not output_profile.is_relative_to(ROOT / 'configs'):
        raise ValueError('Outputs must stay in X-Boot artifacts/configs')
    ramdisk = out / 'diagnostic-ramdisk.lz4'
    evidence = out / 'ramdisk-verification.json'
    if ramdisk.exists() or evidence.exists() or output_profile.exists():
        raise ValueError('Choose new outputs; do not overwrite trial history')
    input_profile_data = args.profile.read_bytes()
    profile = json.loads(input_profile_data)
    spec = profile['android']['ramdisk']
    source = (ROOT / spec['path']).resolve()
    source_before = source.stat()
    compressed = source.read_bytes()
    if digest(compressed) != spec['sha256']:
        raise ValueError('Diagnostic ramdisk source differs from reviewed profile')
    raw = subprocess.run(['lz4', '-d', '-c'], input=compressed,
                         capture_output=True, check=True).stdout
    modified, checks = append_property(raw)
    packed = subprocess.run(['lz4', '-l', '-c'], input=modified,
                            capture_output=True, check=True).stdout
    check_raw = subprocess.run(['lz4', '-d', '-c'], input=packed,
                               capture_output=True, check=True).stdout
    if check_raw != modified:
        raise ValueError('LZ4 round-trip failed')
    out.mkdir(parents=True, exist_ok=True)
    ramdisk.write_bytes(packed)
    updated_profile = copy.deepcopy(profile)
    updated_profile['android']['ramdisk'] = {'path': str(ramdisk.relative_to(ROOT)),
                                             'sha256': digest(packed)}
    normalized = copy.deepcopy(updated_profile)
    normalized['android']['ramdisk'] = profile['android']['ramdisk']
    if normalized != profile:
        raise ValueError('Other boot-profile settings changed')
    output_profile.write_text(json.dumps(updated_profile, indent=2) + '\n')
    if source.read_bytes() != compressed or source.stat().st_mtime_ns != source_before.st_mtime_ns:
        raise ValueError('Source ramdisk changed')
    if args.profile.read_bytes() != input_profile_data:
        raise ValueError('Source profile changed')
    result = {'source': str(source), 'source_sha256': digest(compressed),
              'source_unchanged': True, 'cpio_sha256': digest(modified),
              'ramdisk': str(ramdisk), 'ramdisk_sha256': digest(packed),
              'ramdisk_bytes': len(packed), 'profile': str(output_profile),
              'profile_sha256': digest(output_profile.read_bytes()),
              'lz4_round_trip': True, 'profile_only_android_ramdisk_changed': True,
              'audio_primary': 'default', 'sound_trigger_primary': 'xboot_silent',
              'checks': checks, 'device_actions': False,
              'hardware_audio_behavior_tested': False}
    evidence.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
