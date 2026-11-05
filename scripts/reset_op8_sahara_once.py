#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""One Sahara reset of an already-captured 900e session; no loader/storage.

The destination after reset is device-selected; fastboot is not guaranteed.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import time

from capture_op8_boot_stage import ROOT, decode as decode_stage
from capture_op8_virtual_map import decode as decode_entry
from capture_op8_virtual_descriptors import decode as decode_descriptors
from capture_op8_virtual_return import decode as decode_return
from sahara_memory_debug import DEFAULT_FILES, Usbfs, usb_targets


def verify_bundle(resume, required):
    result = json.loads((resume/'result.private.json').read_text())
    files = result.get('files', [])
    if not result.get('complete') or result.get('missing') or len(files) != len(DEFAULT_FILES) or {x['file'] for x in files} != set(DEFAULT_FILES):
        raise ValueError('A complete seven-file diagnostic capture is required')
    for item in files:
        name = item['file']
        data = (resume/name).read_bytes()
        if len(data) != item['bytes'] or hashlib.sha256(data).hexdigest() != item['sha256']:
            raise ValueError('Diagnostic artifact failed integrity check')
    trial = resume.parent
    if 'stage6' in required and decode_stage((trial/'boot-stage.private.bin').read_bytes())['stage'] != 6:
        raise ValueError('Required EBS stage is unavailable')
    if 'vamap' in required and not decode_entry((trial/'vamap.private.bin').read_bytes())['observed']:
        raise ValueError('Required virtual-map entry is unavailable')
    if 'descriptors' in required and not decode_descriptors((trial/'descriptors.private.bin').read_bytes())['valid']:
        raise ValueError('A valid bounded descriptor record is required')
    if 'return' in required and not decode_return((trial/'return.private.bin').read_bytes())['observed']:
        raise ValueError('A valid virtual-map return record is required')


def return_fastboot(serial):
    deadline = time.monotonic() + 90
    sent = False
    while time.monotonic() < deadline:
        fastboot = subprocess.run(['fastboot','devices'], capture_output=True, text=True, timeout=5, check=True)
        if any(line.split()[:2] == [serial, 'fastboot'] for line in fastboot.stdout.splitlines()):
            product = subprocess.run(['fastboot','-s',serial,'getvar','product'], capture_output=True, text=True, timeout=5, check=True)
            if 'product: kona' not in product.stdout + product.stderr:
                raise ValueError('Unexpected fastboot product')
            return 'fastboot confirmed'
        if not sent:
            devices = subprocess.run(['adb','devices'], capture_output=True, text=True, timeout=5, check=True)
            if any(line.split()[:2] == [serial,'device'] for line in devices.stdout.splitlines()):
                product = subprocess.run(['adb','-s',serial,'shell','getprop','ro.product.device'], capture_output=True, text=True, timeout=5, check=True)
                if product.stdout.strip() != 'instantnoodle':
                    raise ValueError('Unexpected ADB product')
                # One attempt only; no retry on timeout or uncertain outcome.
                sent = True
                try:
                    subprocess.run(['adb','-s',serial,'reboot','bootloader'], timeout=20, check=True)
                except (subprocess.TimeoutExpired, subprocess.CalledProcessError):
                    # Re-enumeration can interrupt ADB after the command was sent.
                    pass
        time.sleep(1)
    return 'fastboot not observed; no further reset attempted'


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--resume', required=True, type=Path)
    ap.add_argument('--serial', required=True, help='exact expected OP8 crash USB serial')
    ap.add_argument('--require', action='append', choices=('stage6','vamap','descriptors','return'), default=[])
    ap.add_argument('--return-fastboot', metavar='ADB_SERIAL')
    args = ap.parse_args()
    os.umask(0o077)
    resume = args.resume.resolve()
    if not resume.is_relative_to(ROOT/'artifacts'):
        raise ValueError('Input must be a private artifact bundle')
    trial = resume.parent
    if 'descriptors' in args.require and not {'stage6','vamap'}.issubset(args.require):
        raise ValueError('Descriptors require stage6 and vamap evidence')
    if 'return' in args.require and not {'stage6','vamap','descriptors'}.issubset(args.require):
        raise ValueError('Return evidence requires stage6, vamap and descriptors')
    if 'vamap' in args.require and 'stage6' not in args.require:
        raise ValueError('Virtual-map evidence requires stage6')
    verify_bundle(resume, set(args.require))
    state = json.loads((resume/'session.private.json').read_text())
    table = (resume/'table.bin').read_bytes()
    if not args.serial or not args.serial.isascii() or any(c.isspace() for c in args.serial):
        raise ValueError('Require the explicit target USB serial')
    if args.return_fastboot and args.return_fastboot != args.serial:
        raise ValueError('Reset and reboot target serials must match')
    targets = usb_targets(serial=args.serial)
    if len(targets) != 1 or targets[0][0] != state['usb_identity'] or hashlib.sha256(table).hexdigest() != state['table_sha256']:
        raise ValueError('Crash session changed')
    # The exclusive durable attempt file prevents accidental duplicate resets.
    attempt = trial/'sahara-reset-attempt.private.json'
    fd = os.open(attempt, os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_CLOEXEC, 0o600)
    try:
        payload = json.dumps({'usb_identity': targets[0][0], 'operation': 'one Sahara reset request; outcome unconfirmed'})
        view = memoryview(payload.encode())
        while view:
            n = os.write(fd, view)
            if n <= 0:
                raise IOError('Short attempt record write')
            view = view[n:]
        os.fsync(fd)
    finally:
        os.close(fd)
    def still_bound():
        return any(identity==state['usb_identity'] and device==targets[0][1]
                   for identity,device in usb_targets(serial=args.serial))
    transport = Usbfs(targets[0][1],before_claim=still_bound)
    try:
        transport.write(struct.pack('<II', 7, 8))
        try:
            response = transport.read(512)
            if len(response) != 8 or struct.unpack('<II', response) != (8, 8):
                print('Reset request sent; response unexpected, do not retry automatically')
            else:
                print('Sahara reset response received; boot destination not yet known')
        except OSError:
            print('Reset request sent; device disconnected or response unavailable, do not retry automatically')
    finally:
        try:
            transport.close()
        except OSError:
            pass
    if args.return_fastboot:
        print(return_fastboot(args.return_fastboot))


if __name__ == '__main__':
    main()
