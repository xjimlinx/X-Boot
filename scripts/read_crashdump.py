#!/usr/bin/env python3
"""Read Sahara MemoryDebug table and bounded small regions; never reset/write storage."""
import struct,json,pathlib,usb.core,usb.util
out=pathlib.Path('artifacts/dualboot-half/crashdump-usb'); out.mkdir(exist_ok=True)
d=usb.core.find(idVendor=0x05c6,idProduct=0x900e)
if d is None: raise SystemExit('No crashdump device')
usb.util.claim_interface(d,0)
def rd(n): return bytes(d.read(0x81,n,timeout=3000))
def wr(b): return d.write(1,b,timeout=3000)
def memory(a,n):
 wr(struct.pack('<IIQQ',0x11,24,a,n)); r=bytearray()
 while len(r)<n:
  data=rd(min(n-len(r),1024*1024)+512)
  if not data: raise RuntimeError('Unexpected zero-length memory payload')
  r.extend(data)
 if len(r)!=n: raise RuntimeError('Memory response size mismatch')
 return bytes(r)
p=rd(4096); print('Initial',p.hex(),flush=True)
cmd=struct.unpack_from('<I',p)[0]
if cmd==1:
 if len(p)!=48 or struct.unpack_from('<I',p,20)[0]!=2: raise SystemExit('Unexpected mode')
 wr(struct.pack('<12I',2,48,2,1,0,2,0,0,0,0,0,0)); p=rd(4096); cmd=struct.unpack_from('<I',p)[0]
if cmd!=16 or len(p)!=24: raise SystemExit('No MEM_DEBUG64')
a,n=struct.unpack_from('<QQ',p,8)
if n>65536 or n%64: raise SystemExit('Invalid table')
t=memory(a,n); (out/'table.bin').write_bytes(t); regions=[]
for i in range(0,n,64):
 typ,a,size,name,file=struct.unpack_from('<QQQ20s20s',t,i)
 name=name.split(b'\0')[0].decode('ascii','replace'); file=file.split(b'\0')[0].decode('ascii','replace')
 regions.append(dict(type=typ,address=a,length=size,name=name,file=file))
print(json.dumps(regions,indent=2),flush=True); (out/'regions.json').write_text(json.dumps(regions,indent=2))
for r in regions:
 if r['length']>32*1024*1024 or not r['file'] or pathlib.Path(r['file']).name!=r['file']: continue
 if any(w in r['file'].upper() for w in ['DDR','MEMORY']): continue
 target=out/r['file']; total=0
 print('Reading',r['file'],r['length'],flush=True)
 with target.with_suffix(target.suffix+'.partial').open('wb') as f:
  while total<r['length']:
   size=min(1024*1024,r['length']-total); f.write(memory(r['address']+total,size)); total+=size
 target.with_suffix(target.suffix+'.partial').rename(target)
usb.util.release_interface(d,0)
print('Done; no reset sent',flush=True)
