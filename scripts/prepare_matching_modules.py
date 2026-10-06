#!/usr/bin/env python3
"""Read-only reference import; every transformation uses X-Boot copies."""
import argparse,hashlib,json,pathlib,shutil,struct,subprocess
REPO=pathlib.Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--output',type=pathlib.Path,default=REPO/'artifacts/arch-touch-fix')
parser.add_argument('--running-btf-sha256',required=True,help='SHA verified by the device owner; kernelrelease alone is insufficient')
args=parser.parse_args()
ROOT=args.output.resolve()
assert ROOT.is_relative_to(REPO/'artifacts'), 'Output must stay inside X-Boot/artifacts'
import os
MAINLINE=pathlib.Path(os.environ.get('OP8_MAINLINE', REPO.parent/'MainlineLinux-OP8'))
BUILD=MAINLINE/'build/kernel-7.2.5-op8'
SRC=MAINLINE/'artifacts/linux-7.2.5-op8/modules-root/lib/modules/7.2.5-op8-mainline'
REL='7.2.5-op8-mainline'
DST=ROOT/'fullmodules/lib/modules'/REL
EXPECTED=args.running_btf_sha256
assert len(EXPECTED)==64 and all(c in '0123456789abcdef' for c in EXPECTED)
def sha(b):return hashlib.sha256(b).hexdigest()
def sections(b):
 assert b[:6]==b'\x7fELF\x02\x01'
 off=struct.unpack_from('<Q',b,40)[0]; ent,n,strings=struct.unpack_from('<HHH',b,58)
 hs=[struct.unpack_from('<IIQQQQIIQQ',b,off+i*ent) for i in range(n)]
 ns=b[hs[strings][4]:hs[strings][4]+hs[strings][5]]
 out={}
 for h in hs:
  name=ns[h[0]:].split(b'\0',1)[0].decode()
  # NOBITS have no stored bytes; preserve meaningful allocated sections plus split BTF.
  if h[1]!=8 and (h[2]&2 or name in ('.BTF','.BTF.ext','.modinfo')):
   out[name]=sha(b[h[4]:h[4]+h[5]])
 return out
order=[p.strip()[:-2]+'.ko' for p in (BUILD/'modules.order').read_text().splitlines() if p.strip()]
if DST.exists():raise SystemExit('Output already exists; refusing overwrite')
ROOT.mkdir(parents=True,exist_ok=True)
# Never invoke objcopy with a reference input. Even dump-section can rewrite it.
vmlinux_copy=ROOT/'vmlinux.audit-copy'
shutil.copy2(BUILD/'vmlinux',vmlinux_copy)
btf_file=ROOT/'vmlinux.btf'
subprocess.run(['llvm-objcopy','--dump-section',f'.BTF={btf_file}',str(vmlinux_copy),str(ROOT/'vmlinux.audit-output')],check=True)
assert sha(btf_file.read_bytes())==EXPECTED, 'Reference vmlinux BTF differs from the device-owner evidence'
vmlinux_copy.unlink();(ROOT/'vmlinux.audit-output').unlink()
DST.mkdir(parents=True)
manifest=[]
for path in order:
 source=SRC/'kernel'/(path+'.zst')
 raw=subprocess.check_output(['zstd','-q','-d','-c',str(source)])
 build=(BUILD/path).read_bytes()
 assert sections(raw)==sections(build),f'Production section mismatch: {path}'
 dest=DST/'kernel'/(path+'.zst');dest.parent.mkdir(parents=True,exist_ok=True)
 shutil.copy2(source,dest)
 manifest.append({'path':'kernel/'+path+'.zst','sha256':sha(dest.read_bytes()),'uncompressed_sha256':sha(raw),'production_sections_match_build':True})
for name in ('modules.order','modules.builtin','modules.builtin.modinfo'):
 shutil.copy2(BUILD/name,DST/name)
# Copy a public symbol map solely to this output before running local depmod.
shutil.copy2(BUILD/'System.map',ROOT/'System.map')
r=subprocess.run(['depmod','-b',str(ROOT/'fullmodules'),'-F',str(ROOT/'System.map'),REL],capture_output=True,text=True)
(ROOT/'depmod.log').write_text(r.stdout+r.stderr)
assert r.returncode==0
for p in DST.rglob('*'):
 assert not p.is_symlink()
files=[{'path':str(p.relative_to(ROOT/'fullmodules')),'sha256':sha(p.read_bytes()),'bytes':p.stat().st_size} for p in sorted((ROOT/'fullmodules').rglob('*')) if p.is_file()]
bundle=ROOT/(REL+'-matching-modules.tar.zst')
subprocess.run(['tar','--zstd','-cf',str(bundle),'-C',str(ROOT/'fullmodules'),'lib'],check=True)
result={'release':REL,'running_btf_sha256_parent_confirmed':EXPECTED,'source_artifact_tree':str(SRC),'build_tree':str(BUILD),'module_count':len(order),'production_allocated_and_btf_sections_all_match':True,'depmod_exit':r.returncode,'files':files,'modules':manifest,'bundle':str(bundle),'bundle_sha256':sha(bundle.read_bytes()),'bundle_bytes':bundle.stat().st_size,'no_build_or_source_symlinks':True,'device_actions':False,'reference_inputs_modified_by_this_script':False}
(ROOT/'matching-modules-manifest.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps({k:v for k,v in result.items() if k not in ('files','modules')},indent=2))
