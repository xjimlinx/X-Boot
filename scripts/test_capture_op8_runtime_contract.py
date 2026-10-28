#!/usr/bin/env python3
import struct
from capture_op8_runtime_contract import decode, MAGIC

data = bytearray(struct.pack('<QII8Q8I8I2I', MAGIC, 1, 152, *range(8),
                             *([5] * 8), *([1] * 8), 0, 0))
h = 2166136261
for byte in data:
    h = ((h ^ byte) * 16777619) & 0xffffffff
struct.pack_into('<I', data, 144, h)
result = decode(data)
assert result['services']['reset_system']['pointer'] == '0000000000000002'
assert result['services']['set_variable']['memory_type'] == 5
for bad in (bytes(data[:-1]), bytes(data[:20] + bytes([data[20] ^ 1]) + data[21:])):
    try:
        decode(bad)
    except ValueError:
        continue
    raise AssertionError('Malformed record accepted')
print('PASS runtime contract decoding and corrupt/truncated rejection')
