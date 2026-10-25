"""Actual publisher subprocesses, including killed writers and independent roles."""
import hashlib
import os
from pathlib import Path
import select
import signal
import subprocess
import tempfile
import unittest

import libfdt
from test_repack_xboot import fit

ROOT = Path(__file__).resolve().parents[1]
TARGET = 'oneplus,instantnoodle'


def single(role, revision):
    f = libfdt.Fdt(fit())
    other = 'linux' if role == 'android' else 'android'
    f.del_node(f.path_offset('/configurations/' + other))
    for kind in ('kernel', 'ramdisk', 'fdt'):
        f.del_node(f.path_offset('/images/' + other + '-' + kind))
    f.setprop_str(0, 'description', revision)
    f.pack()
    return bytes(f.as_bytearray())


class PublisherTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.TemporaryDirectory(prefix='fit-publisher-build-')
        cls.binary = Path(cls.work.name) / 'publish'
        subprocess.run(['cc', '-std=gnu11', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
            '-DXBOOT_STORE_TEST', '-fsanitize=address,undefined', '-no-pie',
            str(ROOT / 'tools/fit_store_put.c'), '-lfdt', '-o', str(cls.binary)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.work.cleanup()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix='fit-publisher-case-')
        self.root = Path(self.directory.name)
        self.store = self.root / 'store'
        self.store.mkdir(mode=0o700)
        self.images = {}
        for role in ('android', 'linux'):
            for revision in ('one', 'two'):
                data = single(role, revision)
                path = self.root / (role + '-' + revision + '.itb')
                path.write_bytes(data)
                self.images[role, revision] = path, hashlib.sha256(data).hexdigest()

    def tearDown(self):
        self.directory.cleanup()

    def command(self, role, revision='one', old='-', source=None, digest=None, target=TARGET):
        path, sha = self.images[role, revision]
        return [str(self.binary), str(self.store), role, target, digest or sha,
                old, str(source or path)]

    def run_publish(self, *args, expected=0, **kwargs):
        r = subprocess.run(self.command(*args, **kwargs), capture_output=True, timeout=5)
        self.assertEqual(r.returncode, expected, r.stderr.decode())
        return r

    def test_two_roles_update_independently_with_previous(self):
        self.run_publish('android'); self.run_publish('linux')
        linux_before = (self.store / 'linux.itb').read_bytes()
        self.run_publish('android', 'two', old=self.images['android', 'one'][1])
        self.assertEqual((self.store / 'linux.itb').read_bytes(), linux_before)
        self.assertEqual((self.store / 'android.previous.itb').read_bytes(),
                         self.images['android', 'one'][0].read_bytes())
        android_before = (self.store / 'android.itb').read_bytes()
        self.run_publish('linux', 'two', old=self.images['linux', 'one'][1])
        self.assertEqual((self.store / 'android.itb').read_bytes(), android_before)
        self.assertEqual((self.store / 'linux.previous.itb').read_bytes(), linux_before)

    def test_wrong_hash_role_target_and_stale_update_are_rejected(self):
        self.run_publish('android')
        old = self.images['android', 'one'][1]
        self.run_publish('android', 'two', old=old, digest='0' * 64, expected=1)
        self.run_publish('android', 'two', old=old, target='different,board', expected=1)
        p, sha = self.images['linux', 'one']
        self.run_publish('android', old=old, source=p, digest=sha, expected=1)
        self.run_publish('android', 'two', old='f' * 64, expected=1)
        self.assertEqual((self.store / 'android.itb').read_bytes(),
                         self.images['android', 'one'][0].read_bytes())

    def test_symlink_fifo_and_writable_directory_rejected(self):
        p, sha = self.images['android', 'one']
        link = self.root / 'link'; link.symlink_to(p)
        self.run_publish('android', source=link, expected=1)
        fifo = self.root / 'fifo'; os.mkfifo(fifo)
        self.run_publish('android', source=fifo, expected=1)
        (self.store / 'android.itb').symlink_to(p)
        self.run_publish('android', old=sha, expected=1)
        (self.store / 'android.itb').unlink()
        self.store.chmod(0o777)
        self.run_publish('android', expected=1)

    def test_process_death_and_concurrent_writer_keep_valid_generations(self):
        for stage in ('payload-synced', 'previous-synced', 'current-renamed'):
            with self.subTest(stage=stage):
                current = self.store / 'android.itb'
                current.write_bytes(self.images['android', 'one'][0].read_bytes())
                env = dict(os.environ, XBOOT_STORE_TEST_AT=stage)
                process = subprocess.Popen(self.command('android', 'two', old=self.images['android', 'one'][1]),
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
                try:
                    readable, _, _ = select.select([process.stdout], [], [], 5)
                    self.assertTrue(readable)
                    self.assertEqual(process.stdout.readline().strip(), ('CHECKPOINT ' + stage).encode())
                    self.run_publish('android', 'two', old=self.images['android', 'one'][1], expected=1)
                    process.send_signal(signal.SIGKILL); process.communicate(timeout=3)
                    expected = 'two' if stage == 'current-renamed' else 'one'
                    self.assertEqual(current.read_bytes(), self.images['android', expected][0].read_bytes())
                    if stage != 'payload-synced':
                        self.assertEqual((self.store / 'android.previous.itb').read_bytes(),
                                         self.images['android', 'one'][0].read_bytes())
                finally:
                    if process.poll() is None: process.kill(); process.communicate()


if __name__ == '__main__':
    unittest.main()
