#!/usr/bin/env python3
"""Real matching Linux kernel: UUID/label/marker guards and switch_root in QEMU.

Uses tiny synthetic ARM64 BusyBox roots, never the phone or original Arch image.
"""
import gzip
import hashlib
import json
import os
from pathlib import Path
import select
import struct
import subprocess
import sys
import time
import uuid
import zlib

import libfdt
from formats import newc_entries, replace_init

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'artifacts/qemu-linux-root'
GUID = '61761b39-dd93-4ef7-b5f4-4efbcd9e38e7'


def run(*args, **kwargs):
    return subprocess.run(list(map(str, args)), check=True, **kwargs)


def disk_image(filesystem, destination):
    sector = 512
    first = 2048
    total = first + filesystem.stat().st_size // sector + 2048
    entries = bytearray(128 * 128)
    entries[:16] = uuid.UUID('0fc63daf-8483-4772-8e79-3d69d8477de4').bytes_le
    entries[16:32] = uuid.UUID(GUID).bytes_le
    struct.pack_into('<3Q', entries, 32, first, first + filesystem.stat().st_size // sector - 1, 0)
    entries[56:128] = 'linux_root'.encode('utf-16le').ljust(72, b'\0')
    table_crc = zlib.crc32(entries)
    disk_guid = uuid.UUID('5c3a6c41-ed5a-4f56-a1d6-d40f5b3d7713').bytes_le

    def header(current, other, table):
        blob = bytearray(sector)
        struct.pack_into('<8s4I4Q16sQ3I', blob, 0, b'EFI PART', 0x10000, 92, 0, 0,
                         current, other, 34, total - 34, disk_guid, table, 128, 128, table_crc)
        struct.pack_into('<I', blob, 16, zlib.crc32(blob[:92]))
        return blob

    with destination.open('wb') as out:
        out.truncate(total * sector)
        mbr = bytearray(sector)
        mbr[450] = 0xee
        struct.pack_into('<2I', mbr, 454, 1, total - 1)
        mbr[510:] = b'\x55\xaa'
        out.write(mbr)
        out.write(header(1, total - 1, 2))
        out.write(entries)
        out.seek(first * sector)
        with filesystem.open('rb') as src:
            for block in iter(lambda: src.read(1 << 20), b''):
                out.write(block)
        out.seek((total - 33) * sector)
        out.write(entries)
        out.write(header(total - 1, 1, total - 33))


def fixture(name, busybox, label='xboot-linux-root', marker=True):
    out = OUT / name
    out.mkdir(parents=True, exist_ok=True)
    image = out / 'root.ext4'
    with image.open('wb') as f:
        f.truncate(64 << 20)
    run('mkfs.ext4', '-q', '-F', '-L', label, image)
    script = out / 'init'
    script.write_text('''#!/bin/sh
/bin/busybox grep -q ' / ext4 rw' /proc/mounts || { echo 'XBOOT-ROOT-HANDOFF FAIL'; exit 1; }
echo 'XBOOT-ROOT-HANDOFF PASS: real Linux switched to verified dedicated ext4 root'
while :; do /bin/busybox sleep 30; done
''')
    script.chmod(0o755)
    marker_file = out / 'marker'
    marker_file.write_text('oneplus,instantnoodle\n')
    cmds = ['mkdir /bin', 'mkdir /sbin', 'mkdir /etc', 'mkdir /dev', 'mkdir /lib',
            'mkdir /usr', 'symlink /usr/lib ../lib',
            'mkdir /proc', 'mkdir /sys', 'mkdir /run', 'mkdir /var', 'mkdir /var/log',
            f'write {busybox} /bin/busybox', 'set_inode_field /bin/busybox mode 0100755',
            'symlink /bin/sh busybox', f'write {script} /sbin/init',
            'set_inode_field /sbin/init mode 0100755']
    # This pinned BusyBox is dynamically linked; its original loader and
    # libraries must also exist after switch_root replaces the initramfs.
    for path in sorted((OUT / 'lib').iterdir()):
        cmds += [f'write {path} /lib/{path.name}',
                 f'set_inode_field /lib/{path.name} mode 0100755']
    if marker:
        cmds.append(f'write {marker_file} /etc/xboot-root')
    batch = out / 'debugfs.cmd'
    batch.write_text('\n'.join(cmds) + '\n')
    run('debugfs', '-w', '-f', batch, image, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    checked = subprocess.run(['e2fsck', '-fy', str(image)], capture_output=True)
    if checked.returncode not in (0, 1):
        raise ValueError('Fixture filesystem repair failed')
    disk = out / 'disk.img'
    disk_image(image, disk)
    return disk


def exercise(name, disk, expected):
    command = ['qemu-system-aarch64', '-M', 'virt', '-cpu', 'cortex-a72', '-m', '1024',
               '-nographic', '-monitor', 'none', '-nic', 'none',
               '-kernel', str(OUT / 'Image'), '-initrd', str(OUT / 'initramfs.cpio.gz'),
               '-dtb', str(OUT / 'virt-minimal.dtb'),
               '-drive', f'if=none,id=root,format=raw,file={disk}',
               '-device', 'ich9-ahci,id=ahci',
               '-device', 'ide-hd,drive=root,bus=ahci.0',
               '-append', 'console=ttyAMA0 earlycon=pl011,0x9000000 rdinit=/init panic=0 '
                          'xboot.root=PARTUUID=' + GUID]
    proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            stdin=subprocess.DEVNULL)
    data = bytearray()
    start = time.monotonic()
    try:
        while time.monotonic() - start < 45:
            if expected.encode() in data:
                print('PASS ' + name, flush=True)
                return dict(name=name, passed=True, seconds=round(time.monotonic() - start, 2))
            ready, _, _ = select.select([proc.stdout], [], [], 0.2)
            if ready:
                chunk = os.read(proc.stdout.fileno(), 65536)
                if not chunk:
                    break
                data.extend(chunk)
        raise RuntimeError(name + ': expected result absent; see log')
    finally:
        proc.terminate()
        try:
            tail, _ = proc.communicate(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            tail, _ = proc.communicate()
        data.extend(tail)
        (OUT / (name + '.log')).write_bytes(data)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    profile = json.loads((ROOT / 'configs/local-op8-dualboot.json').read_text())
    kernel = (ROOT / profile['linux']['kernel']['path']).resolve().read_bytes()
    ramdisk = (ROOT / profile['linux']['ramdisk']['path']).resolve().read_bytes()
    if hashlib.sha256(kernel).hexdigest() != profile['linux']['kernel']['sha256']:
        raise ValueError('Kernel input identity changed')
    if hashlib.sha256(ramdisk).hexdigest() != profile['linux']['ramdisk']['sha256']:
        raise ValueError('Ramdisk input identity changed')
    (OUT / 'Image').write_bytes(gzip.decompress(kernel))
    (OUT / 'initramfs.cpio.gz').write_bytes(replace_init(ramdisk, (ROOT / 'initramfs/init').read_bytes()))
    busybox = OUT / 'busybox'
    (OUT / 'lib').mkdir(exist_ok=True)
    for name, fields, payload in newc_entries(gzip.decompress(ramdisk)):
        if name.lstrip('./') == 'bin/busybox':
            busybox.write_bytes(payload)
        if name in ('lib/ld-linux-aarch64.so.1', 'lib/libc.so.6', 'lib/libcrypt.so.2'):
            (OUT / name).write_bytes(payload)
    if not busybox.exists():
        raise ValueError('ARM64 BusyBox missing from pinned initramfs')
    run('qemu-system-aarch64', '-M', f'virt,dumpdtb={OUT / "virt.dtb"}', '-cpu', 'cortex-a72',
        '-m', '1024', '-nographic', '-nic', 'none', stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    f = libfdt.Fdt((OUT / 'virt.dtb').read_bytes())
    f.resize(f.totalsize() + 4096)
    for node in ('/pl061@9030000', '/pl031@9010000'):
        off = f.path_offset(node, quiet=(libfdt.NOTFOUND,))
        if off >= 0:
            f.setprop_str(off, 'status', 'disabled')
    f.pack()
    (OUT / 'virt-minimal.dtb').write_bytes(f.as_bytearray())
    cases = [('dedicated-root', 'xboot-linux-root', True, 'XBOOT-ROOT-HANDOFF PASS'),
             ('wrong-label', 'android-data', True, 'Selected partition lacks xboot-linux-root label'),
             ('missing-marker', 'xboot-linux-root', False, 'Missing OP8 X-Boot root marker')]
    results = []
    for name, label, marker, expected in cases:
        results.append(exercise(name, fixture(name, busybox, label, marker), expected))
    (OUT / 'results.json').write_text(json.dumps(dict(tests=results, phone_access=False,
        scope='Matching real Linux 7.2.5 and actual X-Boot PID1, synthetic ARM64 ext4 root on QEMU virt; no OP8 hardware or Arch desktop test'), indent=2) + '\n')


if __name__ == '__main__':
    main()
