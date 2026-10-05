#!/usr/bin/env python3
"""Patch copies of the verified Android partitions; no phone or AOSP writes."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from verify_vendor_erofs import make_addition_tar, restore_root_xattrs, verify as verify_vendor

ROOT = Path(__file__).resolve().parents[1]
AOSP = ROOT.parent / 'AOSP-OP8'
TOOLS = AOSP / 'out/host/linux-x86/bin'
OUT = ROOT / 'artifacts/android-bootfix'
EXPECTED = {'system_a': '165e7c080ad2ee0b065c747e112a237b4a3a85f10b6884c5466b2400df53a754',
            'vendor_a': 'f1c26ae10db29f99a9e72cda9e7c24589505d62edd187907c312e112e8f94444'}
ENV = dict(os.environ, PATH=str(TOOLS) + os.pathsep + os.environ['PATH'])
AVB = [sys.executable, str(AOSP / 'external/avb/avbtool.py')]


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def run(*args):
    p = subprocess.run(list(map(str, args)), env=ENV, capture_output=True, text=True)
    with (OUT / 'image-build.log').open('a') as log:
        log.write(' '.join(map(str, args)) + '\n' + p.stdout + p.stderr)
    p.check_returncode()
    return p.stdout + p.stderr


def footer(image, name, size, salt):
    run(*AVB, 'add_hashtree_footer', '--image', image, '--partition_name', name,
        '--partition_size', size, '--algorithm', 'NONE', '--hash_algorithm', 'sha256',
        '--salt', salt)
    if image.stat().st_size != size:
        raise ValueError('Partition size changed')
    target = OUT / (name + '.img')
    if target.exists():
        target.unlink()
    target.symlink_to(image)
    run(*AVB, 'verify_image', '--image', target)
    (OUT / (name + '-avb-info.log')).write_text(run(*AVB, 'info_image', '--image', image))


def main():
    services = OUT / 'services.jar'
    sm = json.loads((OUT / 'services-manifest.json').read_text())
    if sha(services) != sm['output_sha256']:
        raise ValueError('Services build changed')
    native = ROOT / 'artifacts/android-silent-soundtrigger/sound_trigger.primary.xboot_silent.so'
    native_sha = sha(native)
    if native_sha != 'd9fb0160f2f5255890065461d542a66d74d5feae043cbe523141fb64f887e0ec':
        raise ValueError('Silent HAL build changed')
    bases = {key: OUT / 'base' / (key + '.img') for key in EXPECTED}
    for name, path in bases.items():
        if sha(path) != EXPECTED[name]:
            raise ValueError('Verified partition backup changed: ' + name)
    outputs = {key: OUT / (key + '.img') for key in EXPECTED}
    if any(p.exists() for p in outputs.values()):
        raise ValueError('Choose clean outputs; never patch an already patched image')
    for name, path in outputs.items():
        shutil.copyfile(bases[name], path)
        run(*AVB, 'erase_footer', '--image', path)
    system = outputs['system_a']
    original = OUT / 'original-services.jar'
    header = run('dumpe2fs', '-h', system)
    blocks = int(re.search(r'^Block count:\s+(\d+)', header, re.M)[1])
    extra = max(0, (services.stat().st_size + 4095) // 4096 -
                (original.stat().st_size + 4095) // 4096)
    # Grow only the filesystem into existing AVB padding if the changed file needs it;
    # logical partition boundaries and all other files stay unchanged.
    if extra:
        newblocks = blocks + extra + 32
        maximum = int(run(*AVB, 'add_hashtree_footer', '--partition_size',
                          bases['system_a'].stat().st_size, '--calc_max_image_size').strip())
        if newblocks * 4096 > maximum:
            raise ValueError('Patched services does not fit existing system partition')
        with system.open('r+b') as stream:
            stream.truncate(newblocks * 4096)
        run('resize2fs', system, newblocks)
    run('debugfs', '-w', '-R', 'rm /system/framework/services.jar', system)
    run('debugfs', '-w', '-R', 'write ' + str(services) + ' /system/framework/services.jar', system)
    for field, value in [('uid', '0'), ('gid', '0'), ('mode', '0100644')]:
        run('debugfs', '-w', '-R', 'set_inode_field /system/framework/services.jar ' + field + ' ' + value, system)
    label = OUT / 'services.selinux'
    label.write_bytes(b'u:object_r:system_file:s0\0')
    run('debugfs', '-w', '-R', 'ea_set -f ' + str(label) +
        ' /system/framework/services.jar security.selinux', system)
    recovered = OUT / 'services-readback.jar'
    run('debugfs', '-R', 'dump /system/framework/services.jar ' + str(recovered), system)
    if sha(recovered) != sha(services):
        raise ValueError('Patched services filesystem readback mismatch')
    run('e2fsck', '-fn', system)
    (OUT / 'services-inode.log').write_text(run('debugfs', '-R', 'stat /system/framework/services.jar', system))
    # Directory-source incremental builds replace the root namespace. TAR mode
    # explicitly merges base directories; every ancestor carries original
    # on-disk owner/mode/mtime/xattrs, not the current AOSP build's metadata.
    vendor = outputs['vendor_a']
    addition = OUT / 'vendor-addition.tar'
    make_addition_tar(bases['vendor_a'], native, addition)
    # Pinned erofs-utils has stale errno in --workers parsing; its default uses
    # available processors (32 here). A failed TAR build leaves a 2TiB scratch
    # file: never hash, sparse-convert or deploy it before this return succeeds.
    run(TOOLS / 'mkfs.erofs', '--incremental=data', '--tar=f', '-z', 'lz4hc,9',
        vendor, addition)
    if vendor.stat().st_size > bases['vendor_a'].stat().st_size:
        raise ValueError('Vendor payload exceeds original partition size')
    restore_root_xattrs(bases['vendor_a'], vendor)
    run(TOOLS / 'fsck.erofs', '--extract', vendor)
    for name, image in outputs.items():
        footer(image, name.removesuffix('_a'), bases[name].stat().st_size, EXPECTED[name])
        sparse = OUT / (name + '.sparse.img')
        run(TOOLS / 'img2simg', image, sparse)
        check = OUT / (name + '.roundtrip.img')
        run(TOOLS / 'simg2img', sparse, check)
        if sha(check) != sha(image):
            raise ValueError('Sparse roundtrip mismatch: ' + name)
        check.unlink()
    preservation = verify_vendor(bases['vendor_a'], vendor, OUT / 'vendor-verification')
    (OUT / 'vendor-verification.json').write_text(json.dumps(preservation, indent=2) + '\n')
    result = {'baseline_partitions': EXPECTED, 'services_sha256': sha(services),
              'silent_hal_sha256': native_sha, 'filesystem_growth_blocks': extra + 32 if extra else 0,
              'logical_partition_sizes_unchanged': True, 'avb_algorithm': 'NONE',
              'avb_hashtree_and_fec_preserved': True, 'userdata_written': False,
              'persist_written': False, 'device_operations': False,
              'images': [{'partition': name, 'path': str(image), 'bytes': image.stat().st_size,
                          'sha256': sha(image), 'sparse': str(OUT / (name + '.sparse.img')),
                          'sparse_sha256': sha(OUT / (name + '.sparse.img'))}
                         for name, image in outputs.items()]}
    (OUT / 'images-manifest.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
