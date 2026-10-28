#!/usr/bin/env python3
import struct
from capture_op8_boot_mmu import MAGIC,decode
raw=bytearray(struct.pack('<QII6QII',MAGIC,1,72,4,0x1000,0x2000,0x3000,1,0x4000,0,0))
h=2166136261
for b in raw:h=((h^b)*16777619)&0xffffffff
struct.pack_into('<I',raw,64,h)
r=decode(raw);assert r['registers']['ttbr1_el1']=='0000000000002000'
for bad in (raw[:-1],raw[:20]+bytes([raw[20]^1])+raw[21:],b'\0'*72):
 try:decode(bad)
 except ValueError:continue
 raise AssertionError('corrupt MMU record accepted')
print('PASS MMU record format, length and checksum gates')
