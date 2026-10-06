#!/usr/bin/env python3
"""Install reviewed same-size system_a/vendor_a repairs; preserve data and calibration.

Host plan by default. --apply requires this authorized OP8 in fastbootd, slot A,
matching partition sizes and fully verified unchanged partition backups.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'artifacts/android-bootfix'
from op8_device import serial as _device_serial
SERIAL = _device_serial()


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def variable(name):
    p = subprocess.run(['fastboot', '-s', SERIAL, 'getvar', name],
                       capture_output=True, text=True, check=True, timeout=8)
    match = re.search(re.escape(name) + r':\s*(\S+)', p.stdout + p.stderr)
    if not match:
        raise ValueError('Missing fastboot value: ' + name)
    return match[1]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--apply', action='store_true')
    args = ap.parse_args()
    manifest = json.loads((OUT / 'images-manifest.json').read_text())
    vendor_check = json.loads((OUT / 'vendor-verification.json').read_text())
    if not vendor_check.get('verified'):
        raise ValueError('Complete vendor preservation verification required')
    if not manifest['logical_partition_sizes_unchanged'] or not manifest['avb_hashtree_and_fec_preserved']:
        raise ValueError('Partition size or integrity policy changed')
    if [item['partition'] for item in manifest['images']] != ['system_a', 'vendor_a']:
        raise ValueError('Unexpected partition write scope')
    vendor_image = manifest['images'][1]
    if (vendor_check['updated_sha256'] != vendor_image['sha256']
            or vendor_check['original_sha256'] != manifest['baseline_partitions']['vendor_a']
            or vendor_check['native_hal_sha256'] != manifest['silent_hal_sha256']):
        raise ValueError('Vendor preservation proof must describe these exact images')
    commands = []
    for item in manifest['images']:
        for field, digest in [('path', 'sha256'), ('sparse', 'sparse_sha256')]:
            path = Path(item[field]).resolve()
            if not path.is_relative_to(OUT) or sha(path) != item[digest]:
                raise ValueError('Reviewed image changed: ' + field)
        base = OUT / 'base' / (item['partition'] + '.img')
        if (sha(base) != manifest['baseline_partitions'][item['partition']]
                or base.stat().st_size != item['bytes']):
            raise ValueError('Exact partition rollback backup required')
        commands.append(['fastboot', '-s', SERIAL, 'flash', item['partition'], item['sparse']])
    result = dict(commands=commands, images=manifest['images'], success=False,
                  userdata_written=False, persist_written=False, vbmeta_written=False,
                  recovery_written=False, partitions_resized=False, rebooted=False)
    if not args.apply:
        print(json.dumps(result, indent=2))
        return
    if (variable('is-userspace') != 'yes' or variable('current-slot') != 'a'
            or variable('unlocked') != 'yes'):
        raise ValueError('Expected authorized device fastbootd slot A')
    plan = json.loads((ROOT / 'artifacts/dualboot-half/plan.json').read_text())
    # Recovery ueventd has no by-name node for the newly added linux_root;
    # fastbootd therefore cannot query it. This installer addresses only two
    # existing super logical partitions. The boot-entry installer separately
    # checks both physical partition sizes in the original bootloader.
    if int(variable('partition-size:userdata'), 0) != plan['userdata']['bytes']:
        raise ValueError('Approved Android data capacity changed')
    for item in manifest['images']:
        if int(variable('partition-size:' + item['partition']), 0) != item['bytes']:
            raise ValueError('Logical partition size changed: ' + item['partition'])
    trial = ROOT / 'artifacts/device-trial-20261004' / time.strftime('android-bootfix-flash-%H%M%S')
    trial.mkdir(parents=True)
    result['completed_partitions'] = []
    try:
        for command in commands:
            p = subprocess.run(command, capture_output=True, text=True, timeout=180)
            (trial / (command[-2] + '.log')).write_text(p.stdout + p.stderr)
            print(p.stdout + p.stderr, flush=True)
            p.check_returncode()
            result['completed_partitions'].append(command[-2])
        result['success'] = True
    except BaseException as exc:
        result['error'] = repr(exc)
        raise
    finally:
        (trial / 'result.json').write_text(json.dumps(result, indent=2) + '\n')


if __name__ == '__main__':
    main()
