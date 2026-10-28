#!/usr/bin/env python3
"""Read the 72-byte EBS MMU extension from a current diagnostic crash session."""
import argparse,hashlib,json,os,struct
from pathlib import Path
from sahara_memory_debug import Sahara64,Usbfs,usb_targets
from capture_op8_boot_stage import ROOT,ADDRESS,decode as decode_stage
MAGIC=0x31554d4d384f

def decode(data):
    if len(data)!=72:raise ValueError('invalid MMU record length')
    magic,version,size,*rest=struct.unpack('<QII6QII',data)
    values=rest[:6];checksum,reserved=rest[6:]
    if magic!=MAGIC or version!=1 or size!=72 or reserved:raise ValueError('MMU record absent or malformed')
    tag=bytearray(data);tag[64:68]=b'\0'*4;h=2166136261
    for byte in tag:h=((h^byte)*16777619)&0xffffffff
    if h!=checksum:raise ValueError('MMU record checksum mismatch')
    if values[0] not in (4,8):raise ValueError('unknown capture EL')
    names=('current_el','ttbr0_el1','ttbr1_el1','tcr_el1','sctlr_el1','vbar_el1')
    return {'checksum':f'{checksum:08X}','registers':{k:f'{v:016X}' for k,v in zip(names,values)},
            'scope':'EBS return only; later OS page tables may differ'}

def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--resume',type=Path,required=True);ap.add_argument('--stage',type=Path,required=True);ap.add_argument('--output',type=Path,required=True);args=ap.parse_args();os.umask(0o077)
    resume=args.resume.resolve();stage=args.stage.resolve();out=args.output.resolve()
    if any(not p.is_relative_to(ROOT/'artifacts') for p in (resume,stage,out)) or out.exists():raise ValueError('Need private artifact paths and a new output')
    if stage.parent != resume.parent:raise ValueError('Stage and crash bundle must belong to the same trial')
    if decode_stage(stage.read_bytes())['stage']!=6:raise ValueError('Require verified successful EBS marker')
    state=json.loads((resume/'session.private.json').read_text());table=(resume/'table.bin').read_bytes();targets=usb_targets()
    if len(targets)!=1 or targets[0][0]!=state['usb_identity'] or hashlib.sha256(table).hexdigest()!=state['table_sha256']:raise ValueError('Crash session changed')
    transport=Usbfs(targets[0][1])
    try:data=Sahara64(transport).memory(ADDRESS+64,72)
    finally:transport.close()
    fd=os.open(out,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_CLOEXEC,0o600)
    try:
        view=memoryview(data)
        while view:
            n=os.write(fd,view)
            if n<=0:raise IOError('short record write')
            view=view[n:]
        os.fsync(fd)
    finally:os.close(fd)
    print(json.dumps(decode(data)))
if __name__=='__main__':main()
