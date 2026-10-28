#!/usr/bin/env python3
"""Validate CPU dump-table bounds, type, version and uniqueness guards."""
import struct
from capture_op8_cpu_context import table_info,find_entry,cpu_descriptor,LOW,HIGH,SYS_MAGIC

def table(entries):
 out=bytearray(8+48*len(entries));struct.pack_into('<II',out,0,0x200000,len(entries))
 for i,(id,ty,addr) in enumerate(entries):
  p=8+i*48;struct.pack_into('<I',out,p,id);struct.pack_into('<I',out,p+36,ty);struct.pack_into('<Q',out,p+40,addr)
 return out

def reject(fn,*args):
 try:fn(*args)
 except ValueError:return
 raise AssertionError('invalid dump metadata accepted')
t=table([(0,1,LOW+0x1000)]);assert table_info(t)==1 and find_entry(t,0,1)==LOW+0x1000
cpus=table([(0,0,LOW+0x1000),(1,0,LOW+0x2000),(7,0,LOW+0x3000)])
assert find_entry(cpus,1,0)==LOW+0x2000 and find_entry(cpus,7,0)==LOW+0x3000
reject(find_entry,cpus,2,0)
reject(table_info,t[:-1]);reject(find_entry,table([(0,1,LOW+0x1000),(0,1,LOW+0x2000)]),0,1)
reject(find_entry,table([(0,1,HIGH)]),0,1);reject(find_entry,t,1,1)
d=bytearray(56);struct.pack_into('<II',d,0,0x13,SYS_MAGIC);struct.pack_into('<QQ',d,40,LOW,2048)
assert cpu_descriptor(d)==(LOW,2048)
for field in (0,4,48):
 bad=bytearray(d);bad[field]^=1;reject(cpu_descriptor,bad)
print('PASS CPU dump metadata version, bounds, uniqueness and length checks')
