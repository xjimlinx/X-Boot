#!/usr/bin/env python3
"""Apply the separately authorized current-board 50/50 GPT from offline recovery.

No automatic reboot, format, OS-image writes, or persist writes. Only the two
reviewed GPT regions are written; both are saved/read back and CRC-validated.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import time

from dualboot_gpt import SECTOR, parse_copy, validate_pair

ROOT = Path(__file__).resolve().parents[1]
from op8_device import serial as _device_serial
SERIAL = _device_serial()


def adb(*args, binary=False, timeout=15):
    return subprocess.run(['adb', '-s', SERIAL, *args], check=True,
                          capture_output=True, text=not binary, timeout=timeout).stdout


def shell(command):
    return adb('shell', command).strip()


def read_region(lba, count):
    data = adb('exec-out', f'dd if=/dev/block/sda bs={SECTOR} skip={lba} count={count} 2>/dev/null', binary=True)
    if len(data) != count * SECTOR:
        raise ValueError('Incomplete GPT read')
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    folder = ROOT / 'artifacts/dualboot-half'
    plan = json.loads((folder / 'plan.json').read_text())
    if not args.apply:
        print(json.dumps(plan, indent=2))
        return
    if plan['serial'] != SERIAL or plan['logical_sector_bytes'] != SECTOR:
        raise ValueError('Unexpected authorized target')
    data = {name: (folder / filename).read_bytes() for name, filename in (
        ('old_primary', 'original-primary.bin'), ('old_backup', 'original-backup.bin'),
        ('new_primary', 'new-primary.bin'), ('new_backup', 'new-backup.bin'))}
    for name, blob in data.items():
        if hashlib.sha256(blob).hexdigest() != plan[name + '_sha256']:
            raise ValueError('Prepared GPT changed: ' + name)
    validate_pair(data['new_primary'], data['new_backup'], plan['backup_region_lba'])
    if shell('id -u') != '0' or shell('getprop ro.bootmode') != 'recovery':
        raise ValueError('Only root ADB in offline recovery is permitted')
    if shell('readlink -f /dev/block/by-name/userdata') != '/dev/block/sda23':
        raise ValueError('Unexpected userdata device')
    if shell('cat /sys/block/sda/queue/logical_block_size') != str(SECTOR):
        raise ValueError('Unexpected logical sector size')
    if int(shell('cat /sys/block/sda/size')) * 512 != plan['disk_bytes']:
        raise ValueError('Unexpected UFS LUN capacity')
    mounts = shell('cat /proc/mounts')
    # Entire LUN must be idle; even unrelated mounts could mutate calibration
    # or make kernel partition revalidation unsafe during this offline stage.
    if any(line.split()[0].startswith('/dev/block/') for line in mounts.splitlines()):
        raise ValueError('Recovery still has block filesystems mounted')
    if shell('ls /sys/block/sda/sda23/holders') or shell('ls /sys/block/sda/sda19/holders'):
        raise ValueError('userdata/metadata device-mapper holders still active')
    primary = read_region(0, len(data['old_primary']) // SECTOR)
    backup = read_region(plan['backup_region_lba'], len(data['old_backup']) // SECTOR)
    if primary != data['old_primary'] or backup != data['old_backup']:
        raise ValueError('Current GPT differs from reviewed original; do not overwrite')
    out = ROOT / 'artifacts/device-trial-20261004' / time.strftime('half-gpt-%H%M%S')
    out.mkdir(parents=True)
    (out / 'original-primary.bin').write_bytes(primary)
    (out / 'original-backup.bin').write_bytes(backup)
    (out / 'mounts-before.log').write_text(mounts + '\n')
    result = dict(authorization=plan['user_authorization'], steps=[], success=False,
                  persist_written=False, other_partition_entries_preserved=True,
                  automatic_reboot=False, data_format_performed=False)
    try:
        # Backup first. Do not touch either usable partition region.
        for name, lba in [('new_backup', plan['backup_region_lba']), ('new_primary', 0)]:
            host = out / (name + '.bin')
            host.write_bytes(data[name])
            remote = '/tmp/xboot-' + name + '.bin'
            adb('push', str(host), remote)
            shell(f'dd if={remote} of=/dev/block/sda bs={SECTOR} seek={lba} conv=notrunc && sync')
            readback = read_region(lba, len(data[name]) // SECTOR)
            (out / (name + '-readback.bin')).write_bytes(readback)
            if readback != data[name]:
                raise ValueError('GPT readback mismatch: ' + name)
            parse_copy(readback, lba)
            result['steps'].append(dict(region=name, lba=lba, bytes=len(readback), verified=True))
            print(name + ' written and verified', flush=True)
        validate_pair(read_region(0, len(primary) // SECTOR),
                      read_region(plan['backup_region_lba'], len(backup) // SECTOR),
                      plan['backup_region_lba'])
        result['success'] = True
    except BaseException as exc:
        result['error'] = repr(exc)
        raise
    finally:
        (out / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
        print('Result: ' + str(out / 'result.json'), flush=True)


if __name__ == '__main__':
    main()
