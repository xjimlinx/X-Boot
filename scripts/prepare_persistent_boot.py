#!/usr/bin/env python3
"""Prepare a separate AVB-footer boot container for the unlocked OP8; no device I/O."""
import argparse,hashlib,json,pathlib,shutil,subprocess,sys,tempfile
ROOT=pathlib.Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser(description=__doc__);p.add_argument('--image',type=pathlib.Path,required=True);p.add_argument('--output',type=pathlib.Path,required=True);a=p.parse_args()
source=a.image.resolve();out=a.output.resolve()
if not out.is_relative_to(ROOT/'artifacts') or out.exists():raise SystemExit('Choose a new artifact output')
data=source.read_bytes();source_sha=hashlib.sha256(data).hexdigest()
if len(data)>96*1024*1024 or data[:8]!=b'ANDROID!':raise SystemExit('Invalid OP8 Android boot container')
out.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(source,out)
avb=ROOT.parent/'AOSP-OP8/external/avb/avbtool.py'
subprocess.run([sys.executable,str(avb),'add_hash_footer','--image',str(out),'--partition_name','boot','--partition_size',str(96*1024*1024),'--algorithm','NONE','--salt',source_sha],check=True)
with tempfile.TemporaryDirectory(prefix='avb-check-',dir=out.parent) as tmp:
    # AVB resolves the descriptor's partition name as boot.img, even when the
    # deployment filename carries the slot suffix boot_a.img.
    check=pathlib.Path(tmp)/'boot.img';check.symlink_to(out)
    verify=subprocess.run([sys.executable,str(avb),'verify_image','--image',str(check)],capture_output=True,text=True,check=True)
out.with_suffix('.verify.log').write_text(verify.stdout+verify.stderr)
if source.read_bytes()!=data or out.stat().st_size!=96*1024*1024:raise SystemExit('Image identity/size changed')
r=dict(source=str(source),source_sha256=source_sha,image=str(out),image_sha256=hashlib.sha256(out.read_bytes()).hexdigest(),partition='boot_a',partition_bytes=out.stat().st_size,avb_footer=True,algorithm='NONE',unlocked_and_vbmeta_flags3_required=True,hardware_tested=False,device_operations=False)
out.with_suffix('.manifest.json').write_text(json.dumps(r,indent=2)+'\n');print(json.dumps(r,indent=2))
