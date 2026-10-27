#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Read a >96MiB real ext4 asset, stop storage, then run synthetic ARM64 firmware."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import libfdt
from firmware_format import verify_binding, working_control
from linux_root_smoke import disk_image
from qemu_firmware_smoke import run
import qemu_smoke

ROOT = Path(__file__).resolve().parents[1]
GUID = '61761b39-dd93-4ef7-b5f4-4efbcd9e38e7'
FSUUID = '7399ecf2-0d23-49d9-b571-88a3529ecc7d'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();build=args.build.resolve();out=args.output.resolve()
    if not out.is_relative_to(ROOT/'artifacts'):raise ValueError('Host fixtures stay in artifacts/')
    out.mkdir(parents=True,exist_ok=False)
    fat=out/'payload.fat'
    with fat.open('xb') as f:f.truncate(128*1024**2)
    subprocess.run(['mkfs.fat','-F','32','-i','58425750',str(fat)],check=True,capture_output=True)
    marker=out/'handoff.txt';marker.write_text('Synthetic firmware storage ownership fixture\n')
    subprocess.run(['mcopy','-i',str(fat),str(marker),'::/handoff.txt'],check=True)
    with fat.open('rb') as f:digest=hashlib.file_digest(f,'sha256').hexdigest()
    name='windows-qemu-fat-'+digest[:16]+'.img';path='/boot/xboot-store/'+name
    fs=out/'root.ext4'
    with fs.open('xb') as f:f.truncate(192*1024**2)
    subprocess.run(['mkfs.ext4','-q','-F','-b','4096','-L','linux_root','-U',FSUUID,str(fs)],check=True)
    commands=out/'debugfs.commands';commands.write_text('mkdir /boot\nmkdir /boot/xboot-store\nwrite '+str(fat)+' '+path+'\n')
    subprocess.run(['debugfs','-w','-f',str(commands),str(fs)],check=True,capture_output=True)
    disk=out/'store.raw';disk_image(fs,disk)
    qemu_smoke.OUT=out/'os-fixture';qemu_smoke.fixture(build/'tools/mkimage')
    entry=(ROOT/'tests/payload/entry.S').read_text().replace('.quad image_end - _start','.quad 0x400000')
    (out/'entry.S').write_text(entry)
    subprocess.run(['aarch64-linux-gnu-gcc','-ffreestanding','-fno-stack-protector','-fno-pic','-fno-builtin','-O2',
        '-mgeneral-regs-only','-mstrict-align','-march=armv8-a+crc','-DFIRMWARE_LARGE_INPUT=1','-nostdlib','-static','-Wl,--build-id=none',
        '-Wl,-T,'+str(ROOT/'tests/payload/link.ld'),str(out/'entry.S'),str(ROOT/'tests/payload/firmware.c'),'-o',str(out/'fw.elf')],check=True)
    subprocess.run(['aarch64-linux-gnu-objcopy','-O','binary',str(out/'fw.elf'),str(out/'fw.bin')],check=True)
    firmware=(out/'fw.bin').read_bytes();firmware+=bytes(4*1024**2-len(firmware))
    tree=libfdt.Fdt((qemu_smoke.OUT/'xboot.itb').read_bytes());tree.resize(tree.totalsize()+len(firmware)+8192)
    node=tree.add_subnode(0,'xboot-firmware');tree.setprop_str(node,'compatible','xboot,uefi-arm64-v1');tree.setprop_str(node,'payload-format','fat32-v1')
    tree.setprop(node,'firmware',firmware);tree.setprop(node,'firmware-sha256',hashlib.sha256(firmware).digest())
    child=tree.add_subnode(node,'payload-store')
    for key,value in (('partuuid',GUID),('label','linux_root'),('fsuuid',FSUUID),('path',path)):tree.setprop_str(child,key,value)
    tree.setprop(child,'size',struct.pack('>Q',fat.stat().st_size));tree.setprop(child,'sha256',bytes.fromhex(digest));tree.pack()
    blob=bytes(tree.as_bytearray());verify_binding(blob)
    raw=out/'raw.dtb'
    subprocess.run(['qemu-system-aarch64','-M',f'virt,gic-version=3,dumpdtb={raw}','-cpu','cortex-a72','-m','3G','-display','none','-nic','none'],check=True,capture_output=True)
    control=libfdt.Fdt(raw.read_bytes());control.resize(control.totalsize()+8192)
    parent=control.add_subnode(0,'reserved-memory');control.setprop_u32(parent,'#address-cells',2);control.setprop_u32(parent,'#size-cells',2);control.setprop(parent,'ranges',b'')
    control.pack() # QEMU does not use the Qualcomm pre-relocation runtime importer.
    dt=out/'working.dtb';dt.write_bytes(working_control(bytes(control.as_bytearray())))
    run(build,out,'large-store-positive',blob,dt,'XBOOT-FIRMWARE: PASS','XBOOT-FIRMWARE: FAIL',disk,120)
    for name,key,value in [('bad-fsuuid','fsuuid','0399ecf2-0d23-49d9-b571-88a3529ecc7d'),
                           ('bad-size','size',struct.pack('>Q',fat.stat().st_size+1)),
                           ('bad-hash','sha256',bytes.fromhex(digest)[:-1]+bytes([bytes.fromhex(digest)[-1]^1]))]:
        wrong=libfdt.Fdt(blob);child=wrong.path_offset('/xboot-firmware/payload-store')
        if isinstance(value,str):wrong.setprop_str(child,key,value)
        else:wrong.setprop(child,key,value)
        run(build,out,name,bytes(wrong.as_bytearray()),dt,'external payload refused','XBOOT-FIRMWARE: PASS',disk,120)
    (out/'results.json').write_text(json.dumps({'scope':'QEMU real ext4 + synthetic firmware, not OP8 UFS/UEFI','asset_bytes':fat.stat().st_size,'passed':4},indent=2)+'\n')


if __name__=='__main__':main()
