#!/usr/bin/env python3
"""Check strict marker decoding and truncation/corruption rejection."""
import struct
from capture_op8_boot_stage import MAGIC, decode
for stage in range(1,6):
 data=bytearray(struct.pack('<Q6I',MAGIC,1,32,stage,~stage&0xffffffff,0,0))
 h=2166136261
 for b in data:h=((h^b)*16777619)&0xffffffff
 struct.pack_into('<I',data,24,h)
 assert decode(data)['stage']==stage
 for bad in (data[:-1],data[:20]+bytes([data[20]^1])+data[21:],data[:24]+b'\0\0\0\0'+data[28:]):
  try:decode(bad)
  except ValueError:pass
  else:raise AssertionError('corrupt marker accepted')
print('PASS marker decoding: stages, length, complement and checksum')
