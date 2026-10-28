#!/usr/bin/env python3
"""Exercise summary validation without connecting a device."""
import struct
from capture_op8_ebs_memory import decode, MAGIC, SIZE


def sample(key=42):
    record = bytearray(SIZE)
    struct.pack_into('<QII5Q', record, 0, MAGIC, 1, SIZE, 0, 42, key, 96, 48)
    struct.pack_into('<Q', record, 56 + 7 * 8, 100)
    struct.pack_into('<Q', record, 184 + 7 * 8, 90)
    h = 2166136261
    for byte in record:
        h = ((h ^ byte) * 16777619) & 0xffffffff
    struct.pack_into('<I', record, 312, h)
    return record


result = decode(sample())
assert result['valid'] and result['pages_by_efi_type'][7] == 100
assert result['high_pages_by_efi_type'][7] == 90
assert not decode(sample(41))['valid']
bad = sample()
bad[56] ^= 1
try:
    decode(bad)
    raise AssertionError('Corruption accepted')
except ValueError:
    pass
print('PASS EBS summary validation and corruption rejection')
