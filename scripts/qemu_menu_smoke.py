#!/usr/bin/env python3
"""Run result-page return/console flow in the actual ARM64 X-Boot binary."""
import json
import os
from pathlib import Path
import select
import subprocess
import time

from qemu_smoke import ADDR, OUT, ROOT, fixture


def exercise(image, repeats):
    proc = subprocess.Popen(
        ['qemu-system-aarch64', '-M', 'virt', '-cpu', 'cortex-a72', '-m', '1024',
         '-nographic', '-monitor', 'none', '-nic', 'none',
         '-bios', str(ROOT / 'build/qemu/u-boot.bin'),
         '-device', f'loader,file={OUT / image},addr={ADDR:#x}'],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    log = bytearray()

    def wait(needle, start):
        end = time.monotonic() + 12
        while needle not in log[start:]:
            if time.monotonic() >= end or proc.poll() is not None:
                raise RuntimeError('Missing menu event: ' + repr(needle))
            if select.select([proc.stdout], [], [], .1)[0]:
                chunk = os.read(proc.stdout.fileno(), 65536)
                if not chunk:
                    raise RuntimeError('Menu process output closed')
                log.extend(chunk)
            if b'Synchronous Abort' in log:
                raise RuntimeError('Menu caused an ARM64 abort')

    def send(data):
        before = len(log)
        proc.stdin.write(data)
        proc.stdin.flush()
        return before

    try:
        wait(b'X-Boot> ', 0)
        size = (OUT / 'xboot.itb').stat().st_size
        commands = [f'setenv xboot_addr {ADDR:x}', f'setenv xboot_size {size:x}',
                    'setenv xboot_menu_delay -1',
                    'setenv bootmenu_0 "Verify=xboot menu-check"',
                    'setenv bootmenu_1 "Systems=xboot menu-list"',
                    'setenv bootmenu_2 "Console=xboot menu-console"']
        for command in commands:
            wait(b'X-Boot> ', send(command.encode() + b'\n'))
        wait(b'3. Console', send(b'xboot menu\n'))
        for _ in range(repeats):
            for key, title in [(b'1', b'Boot verification'), (b'2', b'Available systems')]:
                before = send(key)
                wait(b'Press Power / Enter or Esc to return', before)
                assert title in log[before:]
                assert b'X-Boot> ' not in log[before:]
                if image == 'corrupt.itb':
                    assert b'Arch Linux - verification failed' in log[before:]
                else:
                    assert b'XeinOS - verified' in log[before:]
                    assert b'Arch Linux - verified' in log[before:]
                wait(b'3. Console', send(b'\r'))
        before = send(b'3')
        wait(b'X-Boot> ', before)
        assert b"Use 'run menucmd'" in log[before:]
        print(f'PASS {image}: {repeats * 2} result returns and Console exit')
    finally:
        proc.terminate()
        try:
            rest, _ = proc.communicate(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            rest, _ = proc.communicate()
        log.extend(rest)
        (OUT / ('menu-flow-' + Path(image).stem + '.log')).write_bytes(log)


def main():
    fixture()
    exercise('xboot.itb', 16)
    exercise('corrupt.itb', 2)
    (OUT / 'menu-flow-results.json').write_text(json.dumps(
        dict(result_returns=36, valid_and_corrupt_fit=True, console_exit=True,
             actual_arm64_binary=True, device_operations=False), indent=2) + '\n')


if __name__ == '__main__':
    main()
