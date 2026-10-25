"""Native state client and shared block policy, with actual interrupted records."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[1]


class StateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = tempfile.TemporaryDirectory(prefix='xboot-state-build-')
        cls.client = Path(cls.build.name) / 'xboot-config'
        for source, name in [('tools/xboot-config.c', 'xboot-config'), ('tests/state.c', 'state')]:
            subprocess.run(['cc', '-std=c11', '-O1', '-Wall', '-Wextra', '-Werror',
                '-fsanitize=address,undefined', '-no-pie', '-I', str(ROOT / 'src'),
                str(ROOT / source), '-o', str(Path(cls.build.name) / name)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.build.cleanup()

    def setUp(self):
        self.work = tempfile.TemporaryDirectory(prefix='xboot-state-case-')
        self.store = Path(self.work.name)
        self.file = self.store / 'xboot.state'

    def tearDown(self):
        self.work.cleanup()

    def command(self, action, *args, status=0):
        result = subprocess.run([str(self.client), action, str(self.store), *args],
                                capture_output=True, timeout=5)
        self.assertEqual(result.returncode, status, result.stderr.decode())
        return json.loads(result.stdout) if not status else None

    def test_shared_torn_record_and_extent_policy(self):
        subprocess.run([str(Path(self.build.name) / 'state')], check=True)

    def test_preallocated_file_crc_interoperability_and_in_place_updates(self):
        initial = self.command('create')
        self.assertEqual(initial['generation'], 2)
        self.assertEqual(initial['default'], 'last')
        inode = self.file.stat().st_ino
        original = self.file.read_bytes()
        self.assertEqual(len(original), 8192)
        for offset in (0, 4096):
            slot = bytearray(original[offset:offset + 4096])
            crc = struct.unpack_from('<I', slot, 40)[0]
            slot[40:44] = bytes(4)
            self.assertEqual(zlib.crc32(slot), crc)
        updated = self.command('set', 'last', 'linux')
        self.assertEqual(updated['generation'], 3)
        self.assertEqual(updated['file_id'], initial['file_id'])
        self.assertEqual(updated['last'], 'linux')
        self.assertEqual(self.file.stat().st_ino, inode)
        self.assertEqual(self.file.read_bytes()[4096:], original[4096:])
        self.assertEqual(self.command('set', 'timeout', '-1')['timeout'], -1)
        self.command('create', status=1)

    def test_corrupt_new_generation_falls_back_and_native_client_repairs_inactive(self):
        self.command('create'); self.command('set', 'last', 'linux')
        data = bytearray(self.file.read_bytes()); data[44] ^= 0x80
        self.file.write_bytes(data)
        self.assertEqual(self.command('show')['generation'], 2)
        self.assertEqual(self.command('show')['last'], 'android')
        self.assertEqual(self.command('set', 'last', 'linux')['generation'], 3)
        data = bytearray(self.file.read_bytes()); data[0] ^= 1; data[4096] ^= 1
        self.file.write_bytes(data)
        self.command('show', status=1); self.command('set', 'last', 'android', status=1)

    def test_invalid_configuration_and_concurrent_writer_preserve_file(self):
        self.command('create'); before = hashlib.sha256(self.file.read_bytes()).hexdigest()
        for key, value in [('default', 'windows'), ('timeout', '3601'), ('timeout', '-2'),
                           ('remember', 'true'), ('other', 'android')]:
            self.command('set', key, value, status=1)
        with self.file.open('r+b') as fd:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.command('set', 'last', 'linux', status=1)
        self.assertEqual(hashlib.sha256(self.file.read_bytes()).hexdigest(), before)

    def test_symlink_hardlink_fifo_and_wrong_size_rejected(self):
        peer = self.store / 'peer'; peer.write_bytes(b'untouched')
        self.file.symlink_to(peer); self.command('show', status=1); self.file.unlink()
        os.mkfifo(self.file); self.command('show', status=1); self.file.unlink()
        self.command('create'); os.link(self.file, self.store / 'extra')
        self.command('set', 'last', 'linux', status=1); (self.store / 'extra').unlink()
        with self.file.open('ab') as fd: fd.write(b'oversize')
        self.command('show', status=1)
        self.assertEqual(peer.read_bytes(), b'untouched')


if __name__ == '__main__':
    unittest.main()
