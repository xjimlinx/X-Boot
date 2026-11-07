#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""New-file-only durable publication inside an already verified boot-store FD.

This module is streamed to the existing Linux over SSH; never installed in
Android or written to /tmp on the phone. No overwrite or general path writer.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

PARTUUID = "61761b39-dd93-4ef7-b5f4-4efbcd9e38e7"
FSUUID = "7399ecf2-0d23-49d9-b571-88a3529ecc7d"
MIN_FREE_BYTES = 2 * 1024**3


def publish(directory, name, source, size, digest):
    if not re.fullmatch(r"windows-[a-z0-9-]+-[0-9a-f]{16}\.img", name) or name.endswith(".part"):
        raise ValueError("Only a new content-named Windows boot asset is accepted")
    if not re.fullmatch(r"[0-9a-f]{64}", digest) or not name.endswith(digest[:16] + ".img"):
        raise ValueError("Asset name/hash binding mismatch")
    if not 64 <= size <= 768 * 1024**2:
        raise ValueError("Asset exceeds this reviewed staging profile")
    # Boot assets share the live Linux root. Leaving only64MiB admitted a
    # successful transfer but filled that root during accumulated trials.
    # Refuse before creating a staging inode; old images need scoped cleanup.
    space = os.fstatvfs(directory)
    if space.f_bavail * space.f_frsize < size + MIN_FREE_BYTES:
        raise ValueError("Boot asset would leave less than2GiB free on Linux root")
    try:
        os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        pass
    else:
        raise FileExistsError("Never overwrite an existing boot asset")
    staging = name + ".part"
    fd = os.open(staging, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=directory)
    try:
        original = os.fstat(fd)
        os.fsync(directory)
        written, running = 0, hashlib.sha256()
        while written < size:
            data = source.read(min(1024**2, size - written))
            if not data:
                raise EOFError("Short asset stream; owned staging file retained")
            running.update(data)
            position = 0
            while position < len(data):
                n = os.write(fd, data[position:])
                if n <= 0:
                    raise OSError("Short asset write")
                position += n
            written += len(data)
        if running.hexdigest() != digest:
            raise ValueError("Input SHA-256 mismatch; staging file retained")
        os.fsync(fd)
        os.lseek(fd, 0, os.SEEK_SET)
        with os.fdopen(os.dup(fd), "rb") as readback:
            actual = hashlib.file_digest(readback, "sha256").hexdigest()
        if actual != digest or os.fstat(fd).st_size != size:
            raise ValueError("Readback mismatch; staging file retained")
        named = os.stat(staging, dir_fd=directory, follow_symlinks=False)
        if not stat.S_ISREG(named.st_mode) or (named.st_dev, named.st_ino) != (original.st_dev, original.st_ino):
            raise ValueError("Staging identity changed")
        # linkat is an atomic no-replace publication. Existing destinations,
        # including a symlink, cause failure. Both names are owned if interrupted.
        os.link(staging, name, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False)
        os.fsync(directory)
        os.unlink(staging, dir_fd=directory)
        os.fsync(directory)
        return {"name": name, "size": size, "sha256": actual, "inode": original.st_ino,
                "published": True, "readback_verified": True, "existing_files_modified": False}
    finally:
        os.close(fd)


def remote_main(name, size, digest, expected_device, expected_inode):
    if os.uname().machine != "aarch64" or b"oneplus,instantnoodle\0" not in Path('/proc/device-tree/compatible').read_bytes():
        raise ValueError("Not the verified OP8 Linux")
    boot = os.open('/boot', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    directory = os.open('xboot-store', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=boot)
    try:
        owned = os.fstat(directory)
        if (owned.st_dev, owned.st_ino) != (expected_device, expected_inode) or owned.st_uid != 0 or stat.S_IMODE(owned.st_mode) != 0o700:
            raise ValueError("Private boot-store identity changed")
        fs = json.loads(subprocess.check_output(['findmnt', '-J', '-T', '/boot/xboot-store', '-o', 'SOURCE,FSTYPE,OPTIONS,UUID,PARTUUID']))['filesystems']
        if len(fs) != 1 or fs[0]['fstype'] != 'ext4' or fs[0]['uuid'] != FSUUID or fs[0]['partuuid'] != PARTUUID or 'rw' not in fs[0]['options'].split(','):
            raise ValueError("Verified Linux filesystem binding changed")
        print(json.dumps(publish(directory, name, sys.stdin.buffer, size, digest)), flush=True)
    finally:
        os.close(directory)
        os.close(boot)
