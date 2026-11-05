"""Reject stale, corrupt or inconsistent ownership reports before claiming pass."""
import importlib.util
from pathlib import Path
import struct
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('ufs_report', ROOT/'scripts/capture_ufs_handoff.py')
import sys
sys.path.insert(0, str(ROOT/'scripts'))
report = importlib.util.module_from_spec(spec); spec.loader.exec_module(report)


def fixture(status=0, stages=15):
    c = [1, 7, 0x1d84000, 0x3000, 0x1d87000, 0x1c00, 0x40020000,
         0x300, 0x1587031f, 0x15000000, 0x4c017e57, 0x6000004a,
         0xe0, 3, 0x800000e0, 3, 0x1f000, 0xe0, 3,
         0x4e0, 2, 0x800004e0, 2, 0x1f000, 0xe0, 2, 0, 0, 0, 0, 0, 0]
    data = bytearray(struct.pack('<IIIIQII', 1, 304, 0x31534655, 0, status, stages, 0) +
                     bytes(range(16)) + struct.pack('<64I', *(c+c)))
    return seal(data)


def seal(data):
    struct.pack_into('<I', data, 12, 0)
    digest = 2166136261
    for byte in data:
        digest = ((digest ^ byte)*16777619) & 0xffffffff
    struct.pack_into('<I', data, 12, digest)
    return data


class UfsReportTest(unittest.TestCase):
    def test_valid_pass_and_explicit_failed_stage(self):
        self.assertTrue(report.decode(fixture(), bytes(range(16)))['ownership_verified'])
        self.assertFalse(report.decode(fixture(0x8000000000000006, 3), bytes(range(16)))['ownership_verified'])

    def test_wrong_nonce_corruption_and_inconsistent_success(self):
        good = fixture()
        for data, nonce in ((good, bytes(range(1, 17))), (good[:-1], bytes(range(16)))):
            with self.assertRaises(ValueError): report.decode(data, nonce)
        for i in (0, 12, 31, 32, 48, 303):
            bad = bytearray(good); bad[i] ^= 1
            with self.assertRaises(ValueError): report.decode(bad, bytes(range(16)))
        with self.assertRaises(ValueError): report.decode(fixture(0, 7), bytes(range(16)))
        bad = bytearray(good); bad[176+26*4] = 1
        with self.assertRaises(ValueError): report.decode(seal(bad), bytes(range(16)))
        # Equal records still cannot manufacture a running-HCE/aliased claim.
        bad = bytearray(good); bad[48+26*4] = bad[176+26*4] = 1
        with self.assertRaises(ValueError): report.decode(seal(bad), bytes(range(16)))


if __name__ == '__main__': unittest.main()
