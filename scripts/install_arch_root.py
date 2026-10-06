#!/usr/bin/env python3
"""Write only the separately authorized linux_root image from bootloader mode.

Requires the reviewed 50/50 partition sizes, unlocked slot A, clean host rootfs
checks and exact sparse-image hash. Does not wipe data, change slots or reboot.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]
from op8_device import serial as _device_serial
SERIAL = _device_serial()


def sha(path):
    digest = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(8 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def variable(key):
    p = subprocess.run(['fastboot', '-s', SERIAL, 'getvar', key],
                       check=True, capture_output=True, text=True, timeout=5)
    match = re.search(re.escape(key) + r':\s*(\S+)', p.stdout + p.stderr)
    if not match:
        raise RuntimeError('No fastboot value for ' + key)
    return match[1]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--apply', action='store_true')
    ap.add_argument('--root-manifest', type=Path,
                    default=ROOT / 'artifacts/arch-dualboot-matched/manifest.json')
    args = ap.parse_args()
    manifest = json.loads(args.root_manifest.read_text())
    plan = json.loads((ROOT / 'artifacts/dualboot-half/plan.json').read_text())
    image = Path(manifest['sparse']['path'])
    if not image.resolve().is_relative_to(ROOT / 'artifacts'):
        raise ValueError('Image must be in this workspace')
    command = ['fastboot', '-s', SERIAL, 'flash', 'linux_root', str(image)]
    if not args.apply:
        print(json.dumps(dict(command=command, partition_bytes=plan['linux_root']['bytes'],
                              no_reboot=True, userdata_written=False), indent=2))
        return
    if (not manifest.get('matching_modules') or
            manifest['checks'].get('exact_module_tree_and_depmod_indexes') is not True or
            not all(manifest['checks'].values()) or manifest['e2fsck_returncode'] != 0):
        raise ValueError('Offline rootfs verification failed')
    if (manifest['target_partuuid'] != plan['linux_root']['partuuid'] or
            manifest['target_partition_bytes'] != plan['linux_root']['bytes']):
        raise ValueError('Rootfs identity/size does not match approved GPT')
    if sha(image) != manifest['sparse']['sha256']:
        raise ValueError('Sparse image changed since verification')
    if variable('is-userspace') != 'no' or variable('unlocked') != 'yes' or variable('current-slot') != 'a':
        raise ValueError('Expected unlocked original bootloader, active slot A')
    for name in ('userdata', 'linux_root'):
        if int(variable('partition-size:' + name), 0) != plan[name]['bytes']:
            raise ValueError('Wrong reviewed partition size: ' + name)
    out = ROOT / 'artifacts/device-trial-20261004' / time.strftime('arch-root-install-%H%M%S')
    out.mkdir(parents=True)
    result = dict(partition='linux_root', image_sha256=manifest['sparse']['sha256'],
                  authorized=True, userdata_written=False, persist_written=False,
                  boot_partition_written=False, automatic_reboot=False, success=False)
    try:
        print('Installing Arch on dedicated linux_root', flush=True)
        p = subprocess.run(command, capture_output=True, text=True, timeout=1200)
        (out / 'fastboot.log').write_text(p.stdout + p.stderr)
        print(p.stdout + p.stderr, flush=True)
        p.check_returncode()
        result['success'] = True
    except BaseException as exc:
        result['error'] = repr(exc)
        raise
    finally:
        (out / 'result.json').write_text(json.dumps(result, indent=2) + '\n')


if __name__ == '__main__':
    main()
