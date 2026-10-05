#!/usr/bin/env python3
"""Execute unchanged production grow script with simulated command boundaries.

No block device is opened. The accepted-path resize stub intentionally fails,
so production execution never reaches its real /var/lib marker write.
"""
import json
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'rootfs/arch-dualboot/xboot-grow-root'
HARNESS = r'''
function [ {
    if builtin [ "$1" = -b ]; then builtin [ "$2" = /dev/simulated_linux_root ]; return; fi
    if builtin [ "$1" = -f ] && builtin [ "$2" = /var/lib/xboot/root-grown ]; then return 1; fi
    builtin [ "$@"
}
function cat { if builtin [ "$1" = /etc/xboot-root ]; then printf '%s\n' "$BOARD"; else return 99; fi; }
function findmnt { if builtin [ "$3" = SOURCE ]; then echo /dev/disk/by-label/xboot-linux-root; else printf '%s\n' "$FSTYPE"; fi; }
function readlink { echo /dev/simulated_linux_root; }
function blkid {
    case "$2" in LABEL) echo "$LABEL";; PARTLABEL) echo "$PARTLABEL";; PARTUUID) echo "$PARTUUID";; UUID) echo simulated-fs-uuid;; *) return 99;; esac
}
function blockdev { printf '%s\n' "$BYTES"; }
function resize2fs { printf '%s\n' "$1" >"$CAPTURE"; return 77; }
function install { echo 'Unexpected real filesystem mutation attempt' >&2; return 99; }
source "$1"
'''


def main():
    baseline = {'BOARD': 'oneplus,instantnoodle', 'FSTYPE': 'ext4',
                'LABEL': 'xboot-linux-root', 'PARTLABEL': 'linux_root',
                'PARTUUID': '61761b39-dd93-4ef7-b5f4-4efbcd9e38e7',
                'BYTES': '118004645888'}
    cases = [('matching-root', {}, True)] + [
        ('wrong-' + field.lower(), {field: value}, False) for field, value in [
            ('BOARD', 'another-board'), ('FSTYPE', 'f2fs'),
            ('LABEL', 'android-data'), ('PARTLABEL', 'userdata'),
            ('PARTUUID', 'another-partition'), ('BYTES', '118004645887'),
            ('BYTES', '118004645889')]]
    results = []
    with tempfile.TemporaryDirectory(prefix='xboot-grow-guard-') as tmp:
        for index, (name, change, should_reach_resize) in enumerate(cases):
            capture = Path(tmp) / str(index)
            env = {**os.environ, **baseline, **change, 'CAPTURE': str(capture)}
            p = subprocess.run(['bash', '-c', HARNESS, 'grow-test', str(SCRIPT)],
                               env=env, capture_output=True, text=True)
            assert p.returncode != 0  # Even success-path simulated resize fails safely.
            assert capture.exists() == should_reach_resize, (name, p.stderr)
            if should_reach_resize:
                assert capture.read_text().strip() == '/dev/simulated_linux_root'
            results.append({'case': name, 'pass': True,
                            'resize_attempted': should_reach_resize})
    print(json.dumps({'production_script': str(SCRIPT), 'cases': results,
                      'real_block_or_host_root_write': False}, indent=2))


if __name__ == '__main__':
    main()
