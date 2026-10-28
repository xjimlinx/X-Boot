#!/usr/bin/env python3
"""Read only the diagnostic's fixed 32-byte marker from a current 900e session."""
import argparse, hashlib, json, os, struct
from pathlib import Path
from sahara_memory_debug import Sahara64, Usbfs, parse_table, usb_targets
ROOT=Path(__file__).resolve().parents[1]
ADDRESS=0x98b00000
MAGIC=0x314547415453384f
STAGES={1:'input-preflight-complete',2:'wimboot-entered',3:'exit-boot-services-notified',4:'fatal-trampoline-entered',5:'start-image-returned',6:'exit-boot-services-returned-success',7:'exit-boot-services-returned-error'}

def decode(data):
    if len(data)!=32: raise ValueError('invalid marker length')
    magic,version,size,stage,inverse,checksum,reserved=struct.unpack('<Q6I',data)
    if magic!=MAGIC or version!=1 or size!=32 or stage not in STAGES or inverse!=(~stage & 0xffffffff) or reserved:
        raise ValueError('marker absent, overwritten or invalid')
    tag=bytearray(data);tag[24:28]=b'\0'*4;h=2166136261
    for byte in tag:h=((h^byte)*16777619)&0xffffffff
    if h!=checksum:raise ValueError('marker checksum mismatch')
    return {'stage':stage,'meaning':STAGES[stage], 'checksum':f'{checksum:08X}'}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--resume',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();os.umask(0o077)
    resume=args.resume.resolve();output=args.output.resolve()
    if not resume.is_relative_to(ROOT/'artifacts') or not output.is_relative_to(ROOT/'artifacts'):
        raise ValueError('Private input/output must remain under artifacts')
    if output.exists():raise ValueError('Refusing to overwrite output')
    targets=usb_targets()
    if len(targets)!=1:raise RuntimeError('Need exactly one crashdump target')
    identity,device=targets[0]
    state=json.loads((resume/'session.private.json').read_text());table=(resume/'table.bin').read_bytes()
    if state['usb_identity']!=identity or state['table_sha256']!=hashlib.sha256(table).hexdigest():
        raise ValueError('Resume does not match the current USB generation')
    regions=parse_table(table)
    if not any(r['file']=='DDRCS0_0.BIN' and r['address']<=ADDRESS and ADDRESS+32<=r['address']+r['length'] for r in regions):
        raise ValueError('Expected marker address is absent from DDR map')
    fd=os.open(output,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_CLOEXEC,0o600)
    transport=None
    try:
        transport=Usbfs(device);data=Sahara64(transport).memory(ADDRESS,32)
        view=memoryview(data)
        while view:
            written=os.write(fd,view)
            if written <= 0: raise IOError('short marker write')
            view=view[written:]
        os.fsync(fd)
    finally:
        if transport is not None:transport.close()
        os.close(fd)
    print(json.dumps(decode(data)))
if __name__=='__main__':main()
