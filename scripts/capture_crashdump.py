#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Export small declared crash diagnostics from one 05c6:900e USB target.

No phone disk access, flashing, loader upload, reset or USB reset. Large DDR,
firmware and modem dumps are not exported. Missing named diagnostics are noted.
Use --resume only for the exact same USB enumeration after a previous read.
"""
import argparse,hashlib,json,os
from pathlib import Path
from sahara_memory_debug import Sahara64,Usbfs,parse_table,usb_targets,DEFAULT_FILES,MAX_READ
ROOT=Path(__file__).resolve().parents[1]

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--serial',required=True,help='exact expected crashdump USB serial; never select another attached phone')
    parser.add_argument('--resume',type=Path,help='previous bundle from this same USB enumeration')
    args=parser.parse_args();os.umask(0o077)
    out=args.output.resolve()
    if not out.is_relative_to(ROOT/'artifacts') or out.exists():raise ValueError('Choose a new ignored artifacts directory')
    if not args.serial or len(args.serial)>64 or not args.serial.isascii() or any(c.isspace() for c in args.serial):
        raise ValueError('Require one exact expected USB serial')
    targets=usb_targets(serial=args.serial)
    if len(targets)!=1:raise RuntimeError('Need exactly one crashdump USB target')
    identity,device=targets[0]
    cached=None
    if args.resume:
        resume=args.resume.resolve()
        if not resume.is_relative_to(ROOT/'artifacts'):raise ValueError('Resume source must be an existing private artifact')
        state=json.loads((resume/'session.private.json').read_text())
        cached=(resume/'table.bin').read_bytes()
        if state['usb_identity']!=identity or hashlib.sha256(cached).hexdigest()!=state['table_sha256']:
            raise ValueError('Stale/mismatched USB enumeration or cached table')
        parse_table(cached)
    out.mkdir(parents=True,mode=0o700)
    # Revalidate after opening but before any interface claim/protocol request.
    # A disconnected target must not be replaced by another phone's enumeration.
    def still_bound():return any(i==identity and p==device for i,p in usb_targets(serial=args.serial))
    transport=Usbfs(device,before_claim=still_bound);report={'scope':'RAM debug reads only; no image/storage/reset commands','files':[],'missing':[]}
    try:
        reader=Sahara64(transport);table=reader.start() if cached is None else cached
        records=parse_table(table)
        (out/'table.bin').write_bytes(table)
        (out/'regions.private.json').write_text(json.dumps(records,indent=2)+'\n')
        (out/'session.private.json').write_text(json.dumps({'usb_identity':identity,'table_sha256':hashlib.sha256(table).hexdigest()},indent=2)+'\n')
        for name in DEFAULT_FILES:
            region=next((r for r in records if r['file']==name),None)
            if region is None:report['missing'].append(name);continue
            if region['type']!=1 or region['length']>MAX_READ:raise ValueError('Unexpected diagnostic type/extent: '+name)
            data=reader.region(region);(out/name).write_bytes(data)
            report['files'].append({'file':name,'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()})
        report['complete']=True
    finally:
        transport.close()
        (out/'result.private.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'complete':True,'diagnostic_files':len(report['files']),'output':str(out),'storage_operations':False}))
if __name__=='__main__':main()
