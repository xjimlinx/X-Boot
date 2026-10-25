#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Writable synthetic state-file fixtures. Never opens or discovers a phone."""
import argparse
import json
import os
from pathlib import Path
import re
import select
import struct
import subprocess
import time
import zlib

import libfdt

import qemu_smoke
from qemu_storage_smoke import disk, independent, selector, LINUX_UUID, ADDR
from bind_settings import bind

ROOT = Path(__file__).resolve().parents[1]


def run(build, out, name, bundle, image, commands, expected, forbidden=()):
    fit = out / (name + '.itb')
    fit.write_bytes(bundle)
    command = ['qemu-system-aarch64', '-M', 'virt', '-cpu', 'cortex-a72', '-m', '1024',
               '-nographic', '-monitor', 'none', '-nic', 'none', '-bios', str(build / 'u-boot.bin'),
               '-device', f'loader,file={fit},addr={ADDR:#x}',
               '-drive', f'if=none,file={image},format=raw,id=state,cache=directsync',
               '-device', 'virtio-blk-device,drive=state']
    process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT)
    data = bytearray()

    def wait(needle, begin=0):
        deadline = time.monotonic() + 35
        while needle not in data[begin:]:
            if time.monotonic() > deadline or process.poll() is not None:
                raise RuntimeError(name + ': missing ' + repr(needle))
            ready, _, _ = select.select([process.stdout], [], [], .1)
            if ready:
                chunk = os.read(process.stdout.fileno(), 65536)
                if not chunk:
                    raise RuntimeError(name + ': console closed')
                data.extend(chunk)

    try:
        wait(b'X-Boot> ')
        setup = [f'setenv xboot_addr {ADDR:x}', f'setenv xboot_size {len(bundle):x}']
        for command in setup + commands:
            start = len(data)
            process.stdin.write(command.encode() + b'\n'); process.stdin.flush()
            if command.startswith('xboot boot') or command == 'xboot menu':
                break
            wait(b'X-Boot> ', start)
        for needle in expected:
            wait(needle.encode())
        if any(needle.encode() in data for needle in forbidden):
            raise RuntimeError(name + ': forbidden output')
        if b'Synchronous Abort' in data or b'XBOOT-HANDOFF: FAIL' in data:
            raise RuntimeError(name + ': CPU/payload failure')
    finally:
        process.terminate()
        try:
            tail, _ = process.communicate(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill(); tail, _ = process.communicate()
        data.extend(tail)
        (out / (name + '.log')).write_bytes(data)
    print('PASS', name, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build', type=Path, default=ROOT / 'build/state-qemu')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    out, build = args.out.resolve(), args.build.resolve()
    if not out.is_relative_to(ROOT) or not build.is_relative_to(ROOT):
        raise ValueError('all output/build paths must stay in X-Boot')
    out.mkdir(parents=True, exist_ok=False)
    config = (build / '.config').read_text()
    if 'CONFIG_XBOOT_STATE=y' not in config or 'CONFIG_XBOOT_QEMU_TEST=y' not in config:
        raise ValueError('use the QEMU --state build')
    client = out / 'xboot-config'
    subprocess.run(['cc', '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror', '-I', str(ROOT / 'src'),
                    str(ROOT / 'tools/xboot-config.c'), '-o', str(client)], check=True)
    qemu_smoke.fixture(mkimage=build / 'tools/mkimage')
    bundle = (qemu_smoke.OUT / 'xboot.itb').read_bytes()
    directory = out / 'input/boot/xboot-store'; directory.mkdir(parents=True, mode=0o700)
    metadata = json.loads(subprocess.check_output([str(client), 'create', str(directory)]))
    for role in ('android', 'linux'):
        (directory / (role + '.itb')).write_bytes(independent(bundle, role))
    fs = out / 'initial.ext4'
    with fs.open('xb') as stream:
        stream.truncate(64 * 1024 * 1024)
    subprocess.run(['mkfs.ext4', '-q', '-F', '-b', '4096', '-O', 'metadata_csum_seed,orphan_file',
                    '-d', str(out / 'input'), str(fs)], check=True)
    state_path = '/boot/xboot-store/xboot.state'
    for name in ('uid', 'gid'):
        subprocess.run(['debugfs', '-w', '-R', f'set_inode_field {state_path} {name} 0', str(fs)],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    stat = subprocess.check_output(['debugfs', '-R', 'stat ' + state_path, str(fs)], stderr=subprocess.DEVNULL).decode()
    metadata['inode'] = int(re.search(r'Inode:\s*(\d+)', stat)[1])
    physical = subprocess.check_output(['debugfs', '-R', 'blocks ' + state_path, str(fs)], stderr=subprocess.DEVNULL)
    blocks = [int(block) for block in physical.split()]
    if len(blocks) != 2 or len(set(blocks)) != 2:
        raise ValueError('fixture must have exactly two initialized data blocks')
    bound = selector(bundle, {role: {'partuuid': LINUX_UUID, 'partition-label': 'xboot-test-store',
        'path': '/boot/xboot-store/' + role + '.itb'} for role in ('android', 'linux')})
    bound = bind(bound, metadata, LINUX_UUID, 'xboot-test-store', state_path, target='qemu,virt')
    image = out / 'state.img'
    disk(image, [('linux', LINUX_UUID, fs.read_bytes(), 'xboot-test-store')], part_mib=64)
    baseline = fs.read_bytes()
    results = []

    def inspect(name):
        current = out / (name + '.ext4')
        subprocess.run(['dd', 'if=' + str(image), 'of=' + str(current), 'bs=1048576', 'skip=1',
                        'count=64', 'conv=sparse', 'status=none'], check=True)
        after = current.read_bytes()
        changed = [offset // 4096 for offset in range(0, len(after), 4096)
                   if after[offset:offset + 4096] != baseline[offset:offset + 4096]]
        if set(changed) - set(blocks):
            raise RuntimeError(name + ': modified filesystem metadata or peer files')
        check = subprocess.run(['e2fsck', '-fn', str(current)], capture_output=True)
        (out / (name + '-fsck.log')).write_bytes(check.stdout + check.stderr)
        if check.returncode:
            raise RuntimeError(name + ': filesystem check failed')
        raw = b''.join(after[block * 4096:(block + 1) * 4096] for block in blocks)
        data = out / ('inspect-' + name); data.mkdir(mode=0o700)
        (data / 'xboot.state').write_bytes(raw)
        values = json.loads(subprocess.check_output([str(client), 'show', str(data)]))
        results.append({'case': name, 'passed': True, 'state': values,
                        'only_state_data_blocks_changed': True, 'fsck_passed': True})
        return values

    run(build, out, 'initial-read', bound, image, ['xboot state'],
        ['loaded generation 2', 'default=2 last=0 remember=1 delay=3 writable=1 dirty=0'])
    inspect('initial-read')
    run(build, out, 'save-settings', bound, image, ['xboot state', 'setenv xboot_default linux',
        'setenv xboot_menu_delay 3', 'xboot state-save', 'xboot state'],
        ['saved generation 3; peer unchanged', 'default=1 last=0 remember=1 delay=3 writable=1 dirty=0'])
    if inspect('save-settings')['default'] != 'linux': raise RuntimeError('default not persisted')
    run(build, out, 'record-linux', bound, image, ['xboot boot linux'],
        ['loaded generation 3', 'saved generation 4; peer unchanged', 'XBOOT-HANDOFF: linux PASS'])
    if inspect('record-linux')['last'] != 'linux': raise RuntimeError('selection not persisted')
    run(build, out, 'enable-last', bound, image, ['xboot state', 'setenv xboot_default last',
        'xboot state-save', 'xboot state'], ['saved generation 5; peer unchanged', 'default=2 last=1'])
    inspect('enable-last')
    menu = ["setenv bootmenu_0 'Android=xboot boot android'", "setenv bootmenu_1 'Linux=xboot boot linux'"]
    run(build, out, 'remembered-autoboot', bound, image, menu + ['xboot menu'],
        ['loaded generation 5', 'XBOOT-HANDOFF: linux PASS'], ['saved generation 6'])
    inspect('remembered-autoboot')
    runtime = ['fdt addr ${fdtcontroladdr}',
               'fdt set /chosen bootargs "androidboot.verifiedbootstate=orange androidboot.slot_suffix=_a"']
    run(build, out, 'record-android', bound, image, runtime + ['xboot boot android'],
        ['saved generation 6; peer unchanged', 'XBOOT-HANDOFF: android PASS'])
    if inspect('record-android')['last'] != 'android': raise RuntimeError('Android not remembered')
    run(build, out, 'remembered-android', bound, image, runtime + menu + ['xboot menu'],
        ['loaded generation 6', 'XBOOT-HANDOFF: android PASS'], ['saved generation 7'])
    inspect('remembered-android')
    before = image.read_bytes()
    run(build, out, 'embedded-rescue', bound, image, ['xboot boot-embedded linux'],
        ['XBOOT-HANDOFF: linux PASS'], ['loaded generation', 'saved generation', 'read FIT file'])
    if image.read_bytes() != before: raise RuntimeError('embedded rescue accessed/wrote settings')
    inspect('embedded-rescue')
    # Invalid identity, inode and records must never cause a write elsewhere.
    def clone(name):
        path = out / (name + '.img')
        subprocess.run(['cp', '--sparse=always', '--', str(image), str(path)], check=True)
        return path

    def unchanged_case(name, fit, drive, commands, expected):
        before = drive.read_bytes()
        run(build, out, name, fit, drive, commands, expected)
        if drive.read_bytes() != before:
            raise RuntimeError(name + ': unexpected write on rejected state')
        results.append({'case': name, 'passed': True, 'disk_bytes_unchanged': True})

    for name, key, value in [('wrong-file-id', 'file-id', bytes([0x99]) * 16),
                              ('wrong-inode', 'inode', metadata['inode'] + 1)]:
        tree = libfdt.Fdt(bound)
        node = tree.path_offset('/xboot-settings')
        if isinstance(value, int): tree.setprop_u32(node, key, value)
        else: tree.setprop(node, key, value)
        tree.pack()
        unchanged_case(name, bytes(tree.as_bytearray()), clone(name), ['xboot boot linux'],
                       ['settings: load failed', 'XBOOT-HANDOFF: linux PASS'])
    broken = clone('both-corrupt')
    with broken.open('r+b') as stream:
        for block in blocks:
            stream.seek(1024 * 1024 + block * 4096 + 44)
            old = stream.read(1); stream.seek(-1, 1); stream.write(bytes([old[0] ^ 0x80]))
    unchanged_case('both-corrupt', bound, broken, ['xboot boot linux'],
                   ['settings: load failed', 'XBOOT-HANDOFF: linux PASS'])
    wrong_owner = clone('inactive-owner')
    with wrong_owner.open('r+b') as stream:
        stream.seek(1024 * 1024 + blocks[0] * 4096 + 16)
        old = stream.read(1); stream.seek(-1, 1); stream.write(bytes([old[0] ^ 1]))
    unchanged_case('inactive-owner', bound, wrong_owner, ['xboot boot linux'],
                   ['loaded generation 6', 'settings: not saved', 'XBOOT-HANDOFF: linux PASS'])
    overflow = clone('generation-overflow')
    with overflow.open('r+b') as stream:
        for slot, block in enumerate(blocks):
            stream.seek(1024 * 1024 + block * 4096)
            record = bytearray(stream.read(4096))
            struct.pack_into('<Q', record, 32, (1 << 64) - 2 + slot)
            record[40:44] = bytes(4); struct.pack_into('<I', record, 40, zlib.crc32(record))
            stream.seek(-4096, 1); stream.write(record)
    unchanged_case('generation-overflow', bound, overflow, ['xboot boot linux'],
                   ['loaded generation 18446744073709551615', 'settings: not saved', 'XBOOT-HANDOFF: linux PASS'])
    (out / 'results.json').write_text(json.dumps({'tests': results, 'phone_access': False,
        'scope': 'QEMU modern ext4 metadata and state data-block writes, not OP8 cache-flush certification'}, indent=2) + '\n')


if __name__ == '__main__':
    main()
