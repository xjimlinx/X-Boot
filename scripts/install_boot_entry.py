#!/usr/bin/env python3
"""Install the reviewed X-Boot boot_a container on this authorized OP8 only.

Default is a host-only plan. --apply checks hashes, original rollback backup,
unlocked slot A, bootloader mode and the approved partition layout. This writes
only boot_a and does not reboot or modify AVB, recovery, data or persist.
The unsigned footer requires the restored XeinOS vbmeta verification policy.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
from op8_device import serial as _device_serial
SERIAL = _device_serial()


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def variable(key):
    p = subprocess.run(['fastboot', '-s', SERIAL, 'getvar', key],
                       check=True, capture_output=True, text=True, timeout=5)
    value = re.search(re.escape(key) + r':\s*(\S+)', p.stdout + p.stderr)
    if not value:
        raise ValueError('Missing bootloader value: ' + key)
    return value[1]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--manifest', type=Path, required=True)
    ap.add_argument('--apply', action='store_true')
    ap.add_argument('--rollback-image', type=Path, help='explicit accepted installed selector backup, instead of the original Android backup')
    ap.add_argument('--rollback-sha256', help='required exact digest for --rollback-image')
    args = ap.parse_args()
    manifest = json.loads(args.manifest.read_text())
    image = Path(manifest['image']).resolve()
    source = Path(manifest['source']).resolve()
    if not all(p.is_relative_to(ROOT / 'artifacts') for p in (image, source)):
        raise ValueError('Images must be local X-Boot artifacts')
    if (manifest['partition'] != 'boot_a' or manifest['algorithm'] != 'NONE' or
            not manifest['avb_footer'] or
            manifest['partition_bytes'] != 96 * 1024 * 1024 or
            image.stat().st_size != manifest['partition_bytes'] or
            sha(image) != manifest['image_sha256'] or
            sha(source) != manifest['source_sha256'] or
            image.read_bytes()[:source.stat().st_size] != source.read_bytes()):
        raise ValueError('Persistent container identity mismatch')
    profile = json.loads((ROOT / 'configs/local-op8-dualboot.json').read_text())
    original_rollback = (ROOT / profile['android']['boot']['path']).resolve()
    if sha(original_rollback) != profile['android']['boot']['sha256']:
        raise ValueError('Known-good rollback backup changed')
    if bool(args.rollback_image) != bool(args.rollback_sha256):
        raise ValueError('Explicit selector rollback requires both path and digest')
    rollback = args.rollback_image.resolve() if args.rollback_image else original_rollback
    if (not rollback.is_relative_to(ROOT / 'artifacts') or
            not re.fullmatch(r'[0-9a-f]{64}', args.rollback_sha256 or profile['android']['boot']['sha256']) or
            sha(rollback) != (args.rollback_sha256 or profile['android']['boot']['sha256'])):
        raise ValueError('Accepted selector rollback identity mismatch')
    avb = ROOT.parent / 'AOSP-OP8/external/avb/avbtool.py'
    with tempfile.TemporaryDirectory(prefix='avb-install-check-') as tmp:
        check = Path(tmp) / 'boot.img'
        check.symlink_to(image)
        subprocess.run([sys.executable, str(avb), 'verify_image', '--image', str(check)],
                       capture_output=True, text=True, check=True)
    vbmeta = original_rollback.parent / 'vbmeta_a.img'
    info = subprocess.run([sys.executable, str(avb), 'info_image', '--image', str(vbmeta)],
                          capture_output=True, text=True, check=True)
    if not re.search(r'^Flags:\s+3\s*$', info.stdout, re.M):
        raise ValueError('Restored XeinOS vbmeta backup must have flags 3')
    command = ['fastboot', '-s', SERIAL, 'flash', 'boot_a', str(image)]
    result = dict(command=command, image_sha256=manifest['image_sha256'],
                  rollback=str(rollback), rollback_sha256=sha(rollback),
                  restored_vbmeta_backup_flags=3, automatic_reboot=False,
                  persist_written=False, recovery_written=False,
                  userdata_written=False, vbmeta_written=False, success=False)
    if not args.apply:
        print(json.dumps(result, indent=2))
        return
    if (variable('is-userspace') != 'no' or variable('unlocked') != 'yes' or
            variable('current-slot') != 'a' or
            int(variable('partition-size:boot_a'), 0) != manifest['partition_bytes']):
        raise ValueError('Expected unlocked bootloader slot A and 96MiB boot_a')
    plan = json.loads((ROOT / 'artifacts/dualboot-half/plan.json').read_text())
    for name in ('userdata', 'linux_root'):
        if int(variable('partition-size:' + name), 0) != plan[name]['bytes']:
            raise ValueError('Approved dual-boot layout changed: ' + name)
    out = ROOT / 'artifacts/device-trial-20261004' / time.strftime('boot-entry-%H%M%S')
    out.mkdir(parents=True)
    try:
        p = subprocess.run(command, capture_output=True, text=True, timeout=90)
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
