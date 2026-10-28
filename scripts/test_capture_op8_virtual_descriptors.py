#!/usr/bin/env python3
import struct
from capture_op8_virtual_descriptors import decode, MAGIC

data=bytearray(1088)
struct.pack_into('<QIIQQIIIIQQ',data,0,MAGIC,1,1088,48,48,1,1,0,0,0,0)
struct.pack_into('<I4xQQQQ',data,64,6,0x98b00000,0xffff000098b00000,1,0x8000000000000000)
h=2166136261
for byte in data:
    h=((h^byte)*16777619)&0xffffffff
struct.pack_into('<I',data,40,h)
result=decode(data)
assert result['valid'] and len(result['descriptors'])==1 and result['descriptors'][0]['contains_marker']
data[70]^=1
try:
    decode(data)
except ValueError:
    pass
else:
    raise AssertionError('Corrupted descriptor was accepted')
print('PASS virtual-map descriptor bounds, marker range and checksum')
