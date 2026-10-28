#!/usr/bin/env python3
import struct
from capture_op8_virtual_return import decode, MAGIC

assert not decode(bytes(32))['observed']
data=bytearray(struct.pack('<QIIQII',MAGIC,1,32,0,0,0))
h=2166136261
for byte in data:
    h=((h^byte)*16777619)&0xffffffff
struct.pack_into('<I',data,24,h)
assert decode(data)['success']
data[20]^=1
try:
    decode(data)
except ValueError:
    pass
else:
    raise AssertionError('Corrupted return marker accepted')
print('PASS virtual-map return, empty and corrupt marker decoding')
