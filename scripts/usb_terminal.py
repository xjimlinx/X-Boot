#!/usr/bin/env python3
"""Read X-Boot's USB CDC-ACM console or issue a command (no adb/fastboot)."""
import argparse
import errno
import fcntl
import os
from pathlib import Path
import select
import sys
import termios
import time


def discover_ports(sys_tty=Path('/sys/class/tty'), dev=Path('/dev')):
    ports = []
    for tty in sorted(sys_tty.glob('ttyACM*')):
        node = (tty / 'device').resolve()
        for parent in (node, *node.parents):
            try:
                ids = ((parent / 'idVendor').read_text().strip(),
                       (parent / 'idProduct').read_text().strip())
            except OSError:
                continue
            try:
                product = (parent / 'product').read_text().strip()
            except OSError:
                product = ''
            # The Arch payload uses the same development USB IDs for ACM/NCM.
            # Never mistake its login console for a U-Boot command prompt.
            if ids == ('0525', 'a4a7') and product == 'X-Boot USB command console':
                ports.append(dev / tty.name)
            break
    return ports


def open_port(path):
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        attrs = termios.tcgetattr(fd)
        attrs[0] = 0
        attrs[1] = 0
        attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
        attrs[3] = 0
        attrs[4] = attrs[5] = termios.B115200
        attrs[6][termios.VMIN] = 0
        attrs[6][termios.VTIME] = 0
        termios.tcsetattr(fd, termios.TCSANOW, attrs)
        try:
            fcntl.ioctl(fd, termios.TIOCMBIS, (termios.TIOCM_DTR).to_bytes(4, sys.byteorder))
        except OSError as exc:
            if exc.errno != errno.ENOTTY:
                raise
        return fd
    except BaseException:
        os.close(fd)
        raise


def send(fd, data):
    deadline = time.monotonic() + 3
    while data:
        _, ready, _ = select.select([], [fd], [], max(0, deadline - time.monotonic()))
        if not ready:
            raise TimeoutError('USB console write timed out')
        data = data[os.write(fd, data):]


def read_console(fd, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        ready, _, _ = select.select([fd], [], [], max(0, deadline - time.monotonic()))
        if not ready:
            break
        try:
            data = os.read(fd, 8192)
        except OSError as exc:
            if exc.errno == errno.EIO:
                print('\nUSB console disconnected (expected after kernel handoff).', file=sys.stderr)
                return
            raise
        if not data:
            return
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()


def enter_console(fd, key, seconds=8):
    """Wait for the menu and then for its command prompt before sending a line."""
    deadline = time.monotonic() + seconds
    transcript = bytearray()
    selected = False
    while time.monotonic() < deadline:
        if not select.select([fd], [], [], .2)[0]:
            continue
        data = os.read(fd, 8192)
        if not data:
            raise ConnectionError('USB disconnected before Console prompt')
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()
        transcript.extend(data)
        if b'X-Boot>' in transcript:
            return
        if not selected and b'5. Console' in transcript:
            send(fd, key.encode())
            transcript.clear()
            selected = True
    raise TimeoutError('X-Boot Console prompt did not appear; no command sent')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', help='Explicit tty path; otherwise match X-Boot VID/PID')
    parser.add_argument('--list', action='store_true')
    parser.add_argument('--command', help='Open Console entry and execute one U-Boot command')
    parser.add_argument('--from-menu', action='store_true', help='Select Console before --command')
    parser.add_argument('--console-key', default='5', help='Console menu shortcut (default: 5)')
    parser.add_argument('--keys', help='Send literal keys, e.g. 1 for Android or 2 for Linux')
    parser.add_argument('--seconds', type=float, default=10)
    args = parser.parse_args()
    ports = discover_ports()
    if args.list:
        print('\n'.join(map(str, ports)) or 'No X-Boot USB console found.')
        return
    if not args.port and len(ports) != 1:
        parser.error('Expected one X-Boot USB console; use --list or --port.')
    if args.command and ('\n' in args.command or '\r' in args.command):
        parser.error('Use a single command line; embedded newlines are not accepted.')
    if args.seconds <= 0:
        parser.error('--seconds must be positive')
    fd = open_port(args.port or ports[0])
    try:
        if args.keys:
            send(fd, args.keys.encode())
        if args.command:
            if args.from_menu:
                enter_console(fd, args.console_key)
            send(fd, args.command.encode() + b'\r')
        read_console(fd, args.seconds)
    finally:
        os.close(fd)


if __name__ == '__main__':
    main()
