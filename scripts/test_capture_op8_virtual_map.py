#!/usr/bin/env python3
import struct
from capture_op8_virtual_map import decode, MAGIC

assert decode(bytes(64))['observed'] is False
record = bytearray(struct.pack('<QIIQQII3Q', MAGIC, 1, 64, 80, 40, 1, 0, 0, 0, 0))
h = 2166136261
for byte in record:
    h = ((h ^ byte) * 16777619) & 0xffffffff
struct.pack_into('<I', record, 36, h)
assert decode(record)['observed'] and decode(record)['map_size'] == 80
record[20] ^= 1
try:
    decode(record)
except ValueError:
    pass
else:
    raise AssertionError('Corrupted marker was accepted')
print('PASS virtual-map empty, entered and corrupt marker decoding')
