#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise the real X-Boot firmware command with synthetic payloads, not OP8."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import select
import subprocess
import time
import libfdt
import qemu_smoke
from firmware_format import working_control

ROOT = Path(__file__).resolve().parents[1]


def run(build, output, name, blob, control, expected, forbidden, disk=None, timeout=25):
    fit = output / (name + '.itb');fit.write_bytes(blob)
    command = ['qemu-system-aarch64','-M','virt,gic-version=3','-cpu','cortex-a72','-m','3G',
        '-nographic','-monitor','none','-nic','none','-bios',str(build/'u-boot.bin'),'-dtb',str(control),
        '-device',f'loader,file={fit},addr=0x48000000']
    if disk:
        command += ['-drive',f'if=none,file={disk},format=raw,id=store,readonly=on','-device','virtio-blk-pci,drive=store']
    proc = subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    data=bytearray();deadline=time.monotonic()+timeout
    def wait(needle,offset=0):
        while needle not in data[offset:]:
            if offset and b'X-Boot> ' in data[offset:]:raise RuntimeError(name+' returned before expected result')
            if time.monotonic()>deadline or proc.poll() is not None:raise RuntimeError(name+' timed out')
            if select.select([proc.stdout],[],[],.1)[0]:data.extend(os.read(proc.stdout.fileno(),65536))
    try:
        wait(b'X-Boot> ')
        for command in ('setenv xboot_addr 48000000',f'setenv xboot_size {len(blob):x}'):
            before=len(data);proc.stdin.write((command+'\n').encode());proc.stdin.flush();wait(b'X-Boot> ',before)
        before=len(data);proc.stdin.write(b'xboot firmware\n');proc.stdin.flush();wait(expected.encode(),before)
        if forbidden.encode() in data:raise RuntimeError(name+' unexpected firmware handoff')
        print('PASS',name)
    finally:
        proc.terminate()
        try:tail,_=proc.communicate(timeout=3)
        except subprocess.TimeoutExpired:proc.kill();tail,_=proc.communicate()
        data.extend(tail);(output/(name+'.private.log')).write_bytes(data)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();build=args.build.resolve();out=args.output.resolve();out.mkdir(parents=True,exist_ok=False)
    qemu_smoke.OUT=out/'os-fixture';qemu_smoke.fixture(build/'tools/mkimage')
    assembly=(ROOT/'tests/payload/entry.S').read_text().replace('.quad image_end - _start','.quad 0x400000')
    (out/'entry.S').write_text(assembly)
    subprocess.run(['aarch64-linux-gnu-gcc','-ffreestanding','-fno-stack-protector','-fno-pic','-fno-builtin','-O2',
        '-mgeneral-regs-only','-mstrict-align','-nostdlib','-static','-Wl,--build-id=none',
        '-Wl,-T,'+str(ROOT/'tests/payload/link.ld'),str(out/'entry.S'),str(ROOT/'tests/payload/firmware.c'),'-o',str(out/'fw.elf')],check=True)
    subprocess.run(['aarch64-linux-gnu-objcopy','-O','binary',str(out/'fw.elf'),str(out/'fw.bin')],check=True)
    firmware=(out/'fw.bin').read_bytes();assert len(firmware)<=4*1024**2
    firmware+=bytes(4*1024**2-len(firmware));payload=bytes(range(256))*4096
    tree=libfdt.Fdt((qemu_smoke.OUT/'xboot.itb').read_bytes());tree.resize(tree.totalsize()+len(firmware)+len(payload)+4096)
    node=tree.add_subnode(0,'xboot-firmware');tree.setprop_str(node,'compatible','xboot,uefi-arm64-v1');tree.setprop_str(node,'payload-format','crc32-blob-v1')
    for key,value in (('firmware',firmware),('payload',payload)):
        tree.setprop(node,key,value);tree.setprop(node,key+'-sha256',hashlib.sha256(value).digest())
    tree.pack();blob=bytes(tree.as_bytearray())
    raw=out/'raw.dtb'
    subprocess.run(['qemu-system-aarch64','-M',f'virt,gic-version=3,dumpdtb={raw}','-cpu','cortex-a72','-m','3G','-display','none','-nic','none'],check=True,capture_output=True)
    control=libfdt.Fdt(raw.read_bytes());control.resize(control.totalsize()+8192)
    parent=control.add_subnode(0,'reserved-memory');control.setprop_u32(parent,'#address-cells',2);control.setprop_u32(parent,'#size-cells',2);control.setprop(parent,'ranges',b'');control.pack()
    base=bytes(control.as_bytearray());(out/'base.dtb').write_bytes(base);(out/'working.dtb').write_bytes(working_control(base))
    run(build,out,'firmware-positive',blob,out/'working.dtb','XBOOT-FIRMWARE: PASS','XBOOT-FIRMWARE: FAIL')
    bad=libfdt.Fdt(blob);node=bad.path_offset('/xboot-firmware');bad.setprop(node,'payload',bytes([payload[0]^1])+payload[1:])
    run(build,out,'payload-corrupt',bytes(bad.as_bytearray()),out/'working.dtb','payload SHA-256 verification failed','XBOOT-FIRMWARE: PASS')
    run(build,out,'no-early-reservation',blob,out/'base.dtb','missing binding, early working reservation','XBOOT-FIRMWARE: PASS')
    wrong=libfdt.Fdt(blob);wrong.setprop_str(wrong.path_offset('/xboot-firmware'),'compatible','xboot,uefi-arm64-v9')
    run(build,out,'wrong-firmware-abi',bytes(wrong.as_bytearray()),out/'working.dtb','missing binding, early working reservation','XBOOT-FIRMWARE: PASS')
    (out/'results.json').write_text(json.dumps({'scope':'QEMU actual command + synthetic firmware; not OP8/UEFI/WinPE','passed':4},indent=2)+'\n')


if __name__=='__main__':main()
