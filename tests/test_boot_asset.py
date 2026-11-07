"""Actual no-replace publisher: interruptions keep old files and owned staging."""
import hashlib
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from boot_asset_store import publish


class AssetTest(unittest.TestCase):
    def test_root_headroom_refusal_creates_no_file(self):
        data=b'x'*128;digest=hashlib.sha256(data).hexdigest()
        name='windows-test-'+digest[:16]+'.img'
        with tempfile.TemporaryDirectory() as work:
            directory=os.open(work,os.O_RDONLY|os.O_DIRECTORY)
            try:
                # This would pass the old64MiB margin and fill a live root.
                space=SimpleNamespace(f_bavail=1024**3,f_frsize=1)
                with patch('boot_asset_store.os.fstatvfs',return_value=space):
                    with self.assertRaisesRegex(ValueError,'2GiB'):
                        publish(directory,name,io.BytesIO(data),len(data),digest)
                self.assertEqual(list(Path(work).iterdir()),[])
            finally:os.close(directory)

    def test_publish_and_never_replace(self):
        data = bytes(range(256)) * 32
        digest = hashlib.sha256(data).hexdigest()
        name = 'windows-test-' + digest[:16] + '.img'
        with tempfile.TemporaryDirectory() as work:
            directory = os.open(work, os.O_RDONLY | os.O_DIRECTORY)
            try:
                result = publish(directory, name, io.BytesIO(data), len(data), digest)
                self.assertTrue(result['readback_verified'])
                self.assertEqual((Path(work) / name).read_bytes(), data)
                self.assertFalse((Path(work) / (name + '.part')).exists())
                with self.assertRaises(FileExistsError):
                    publish(directory, name, io.BytesIO(b'x' * len(data)), len(data), digest)
                self.assertEqual((Path(work) / name).read_bytes(), data)
            finally:
                os.close(directory)

    def test_short_bad_hash_and_fsync_failure_never_publish(self):
        data = b'correct input' * 64
        digest = hashlib.sha256(data).hexdigest()
        name = 'windows-test-' + digest[:16] + '.img'
        for mode in ('short', 'bad-hash', 'sync'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as work:
                directory = os.open(work, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    value = data[:-1] if mode == 'short' else b'x' * len(data) if mode == 'bad-hash' else data
                    if mode == 'sync':
                        with patch('boot_asset_store.os.fsync', side_effect=OSError('injected fsync failure')):
                            with self.assertRaises(OSError):
                                publish(directory, name, io.BytesIO(value), len(data), digest)
                    else:
                        with self.assertRaises((EOFError, ValueError)):
                            publish(directory, name, io.BytesIO(value), len(data), digest)
                    self.assertFalse((Path(work) / name).exists())
                    self.assertTrue((Path(work) / (name + '.part')).exists())
                finally:
                    os.close(directory)

    def test_symlink_destination_is_never_followed(self):
        data = b'x' * 128;digest = hashlib.sha256(data).hexdigest();name = 'windows-test-' + digest[:16] + '.img'
        with tempfile.TemporaryDirectory() as work:
            keep = Path(work) / 'keep';keep.write_bytes(b'untouched')
            (Path(work) / name).symlink_to(keep)
            directory = os.open(work, os.O_RDONLY | os.O_DIRECTORY)
            try:
                with self.assertRaises(FileExistsError):
                    publish(directory, name, io.BytesIO(data), len(data), digest)
                self.assertEqual(keep.read_bytes(), b'untouched')
            finally:
                os.close(directory)


if __name__ == '__main__':
    unittest.main()
