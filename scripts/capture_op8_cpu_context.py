#!/usr/bin/env python3
"""Bounded per-CPU dump-table capture from the current OP8 900e session.

The table can persist from a previous OS; a valid structure is not freshness
proof. Only the advertised DBI dump reservation is read, never full DDR.
"""
import argparse,hashlib,json,os,struct
from pathlib import Path
from sahara_memory_debug import Sahara64,Usbfs,usb_targets
ROOT=Path(__file__).resolve().parents[1]
LOW,HIGH=0x9e400000,0x9f300000
SYS_MAGIC=0x42445953

def bounded(addr,size):
    if not (isinstance(addr,int) and 0 < size <= 4096 and LOW <= addr <= HIGH-size):
        raise ValueError('dump-table pointer outside bounded DBI region')
    return addr

def table_info(data):
    if len(data)<8:raise ValueError('truncated table header')
    version,count=struct.unpack_from('<II',data)
    if version!=0x200000 or not 0 < count <= 48:raise ValueError('unexpected dump table version/count')
    if len(data)!=8+48*count:raise ValueError('unexpected table length')
    return count

def find_entry(data,ident,kind):
    count=table_info(data);matches=[]
    for i in range(count):
        off=8+48*i;entry,typ=struct.unpack_from('<I32xI',data,off)
        if entry==ident and typ==kind:matches.append(struct.unpack_from('<Q',data,off+40)[0])
    if len(matches)!=1:raise ValueError('missing or ambiguous expected entry')
    return bounded(matches[0],64)

def cpu_descriptor(data):
    if len(data)!=56:raise ValueError('invalid CPU descriptor')
    version,magic=struct.unpack_from('<II',data);addr,length=struct.unpack_from('<QQ',data,40)
    if version!=0x13 or magic!=SYS_MAGIC or length!=2048:raise ValueError('unsupported or invalid CPU context')
    return bounded(addr,length),length

def read_table(reader,addr):
    bounded(addr,8);head=reader.memory(addr,8);version,count=struct.unpack('<II',head)
    if version!=0x200000 or not 0<count<=48:raise ValueError('unsupported table header')
    return reader.memory(bounded(addr,8+48*count),8+48*count)

def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--resume',type=Path,required=True);ap.add_argument('--output',type=Path,required=True);ap.add_argument('--cpu',type=int,choices=range(8),default=0);args=ap.parse_args();os.umask(0o077)
    p=args.resume.resolve();out=args.output.resolve()
    if not p.is_relative_to(ROOT/'artifacts') or not out.is_relative_to(ROOT/'artifacts') or out.exists():raise ValueError('Need new private artifact output')
    state=json.loads((p/'session.private.json').read_text());table=(p/'table.bin').read_bytes();imem=(p/'OCIMEM.BIN').read_bytes();targets=usb_targets()
    if len(imem)!=0x40000 or len(targets)!=1 or targets[0][0]!=state['usb_identity'] or hashlib.sha256(table).hexdigest()!=state['table_sha256']:
        raise ValueError('IMEM or crash session does not match')
    root_addr=struct.unpack_from('<Q',imem,0x3f010)[0];device=Usbfs(targets[0][1])
    try:
        reader=Sahara64(device);root=read_table(reader,root_addr)
        apps_addr=find_entry(root,0,1);apps=read_table(reader,apps_addr)
        descriptor_addr=find_entry(apps,args.cpu,0);descriptor=reader.memory(descriptor_addr,56)
        address,length=cpu_descriptor(descriptor);data=reader.memory(address,length)
    finally:device.close()
    fd=os.open(out,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_CLOEXEC,0o600)
    try:
        view=memoryview(data)
        while view:
            n=os.write(fd,view)
            if n<=0:raise IOError('short CPU context write')
            view=view[n:]
        os.fsync(fd)
    finally:os.close(fd)
    print(json.dumps({'cpu':args.cpu,'bytes':len(data),'version':'1.3','sha256':hashlib.sha256(data).hexdigest(),'freshness':'unverified'}))
if __name__=='__main__':main()
