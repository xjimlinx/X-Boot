#!/usr/bin/env python3
"""Read boot completion, installed patch identities and timing logs on this OP8."""
import argparse
import json
from pathlib import Path
import re
import shlex
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]
from op8_device import serial as _device_serial
SERIAL = _device_serial()


def adb(command, root=False, timeout=8):
    args = ['adb', '-s', SERIAL, 'shell']
    args += ['su', '0', 'sh', '-c', shlex.quote(command)] if root else [command]
    try:
        return subprocess.run(args, capture_output=True, text=True, errors='backslashreplace', timeout=timeout)
    except subprocess.TimeoutExpired:
        return None


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--seconds', type=int, default=240)
    ap.add_argument('--label', default='android-bootfix-observe')
    args = ap.parse_args()
    if not re.fullmatch(r'[a-z0-9-]+', args.label):
        raise ValueError('Unsafe capture label')
    out = ROOT / 'artifacts/device-trial-20261004' / time.strftime(args.label + '-%H%M%S')
    out.mkdir(parents=True)
    observations = []
    start = time.monotonic()
    while time.monotonic() - start < args.seconds:
        p = adb('getprop sys.boot_completed; getprop ro.bootmode; '
                'getprop ro.hardware.audio.primary; getprop ro.hardware.sound_trigger.primary; '
                'getprop ro.boot.xboot; cat /proc/sys/kernel/random/boot_id; cat /proc/uptime',
                root=True, timeout=3)
        if p and p.returncode == 0:
            values = p.stdout.splitlines()
            elapsed = round(time.monotonic() - start, 2)
            observations.append(dict(host_seconds=elapsed, values=values))
            print(json.dumps(observations[-1]), flush=True)
            if values and (values[0] == '1' or len(values) > 1 and values[1] == 'recovery'):
                break
        time.sleep(2)
    captures = {
        'identity': ('id; cat /proc/uptime; cat /proc/sys/kernel/random/boot_id; '
                     'getprop sys.boot_completed; getprop ro.boot.xboot; '
                     'getprop ro.boot.xboot_usb_phy_stage; getprop ro.boot.xboot_usb_phy_error; '
                     'getprop ro.boot.xboot_usb_start_error; getprop ro.hardware.audio.primary; '
                     'getprop ro.hardware.sound_trigger.primary; getprop ro.build.display.id', True),
        'logcat': ('logcat -b all -d -v monotonic', False),
        'kernel': ('dmesg', True),
        'installed-patches': ('sha256sum /system/framework/services.jar '
                              '/vendor/lib/hw/sound_trigger.primary.xboot_silent.so; '
                              'ls -lZ /vendor/lib/hw/sound_trigger.primary.xboot_silent.so; '
                              'grep sound_trigger /proc/$(pidof android.hardware.audio.service)/maps', True),
        'soundtrigger': ('dumpsys soundtrigger; dumpsys soundtrigger_middleware', True),
        'display': ('dumpsys window displays; dumpsys wallpaper', True),
    }
    errors = {}
    for name, (command, root) in captures.items():
        p = adb(command, root=root, timeout=25)
        if p is None:
            errors[name] = 'timeout'
            continue
        (out / (name + '.log')).write_text(p.stdout + p.stderr)
        if p.returncode:
            errors[name] = p.returncode
    log = (out / 'logcat.log').read_text() if (out / 'logcat.log').exists() else ''
    # Event payloads are uptime based even across realtime clock corrections.
    durations = {}
    for event in ('boot_progress_system_run', 'boot_progress_ams_ready',
                  'boot_progress_enable_screen', 'wm_boot_animation_done'):
        found = re.findall(re.escape(event) + r':\s*(\d+)', log)
        if found:
            durations[event + '_seconds'] = int(found[-1]) / 1000
    found = re.findall(r'StartSoundTriggerMiddlewareService took to complete: (\d+)ms', log)
    if found:
        durations['soundtrigger_startup_ms'] = int(found[-1])
    found = re.findall(r'^\s*([0-9.]+).*I init\s*: processing action \(sys.boot_completed=1\)', log, re.M)
    if found:
        durations['boot_complete_seconds'] = float(found[0])
    result = dict(path=str(out), observations=observations, timings=durations,
                  boot_timeout_count=log.count('BOOT TIMEOUT: forcing display enabled'),
                  fatal_exception_count=log.count('FATAL EXCEPTION'),
                  fatal_signal_count=len(re.findall(r'Fatal signal \d+', log)),
                  anr_count=len(re.findall(r'ANR in ', log)),
                  errors=errors, device_mutations=False)
    (out / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2), flush=True)


if __name__ == '__main__':
    main()
