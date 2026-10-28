#!/usr/bin/env python3
import struct
from capture_op8_runtime_contract import MAGIC, NAMES
from compare_op8_runtime_contract import compare

data = bytearray(struct.pack('<QII14Q14I14I2I', MAGIC, 2, 248, *range(1, 15),
                             3, *([5] * 13), 0, *([1] * 13), 0, 0))
h = 2166136261
for byte in data:
    h = ((h ^ byte) * 16777619) & 0xffffffff
struct.pack_into('<I', data, 240, h)
manifest = {'scope': 'QEMU only; no WinPE started in this run', 'qemu_code_sha256': 'f' * 64,
            'samples': [f'{name} ptr={i:016X} type={5:016X} runtime={1:016X}' for i, name in enumerate(NAMES, 1)]}
result = compare(data, manifest)
assert not result['services'][0]['same_lifetime_class']
assert all(x['same_lifetime_class'] for x in result['services'][1:])
manifest['samples'][1] = manifest['samples'][0]
try:
    compare(data, manifest)
except ValueError:
    pass
else:
    raise AssertionError('Duplicate QEMU service accepted')
print('PASS runtime comparison and duplicate sample rejection')
