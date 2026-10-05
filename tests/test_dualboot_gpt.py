"""Actual saved GPT corruption and unrelated-partition preservation checks."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from dualboot_gpt import prepare_half, validate_pair, SECTOR

ROOT = Path(__file__).resolve().parents[1]
SAVED = ROOT / 'artifacts/device-trial-20261004/partition-layout'


@unittest.skipUnless((SAVED / 'primary-gpt.bin').exists(), 'current-board GPT artifacts unavailable')
class SavedGPTTest(unittest.TestCase):
    def setUp(self):
        self.p = (SAVED / 'primary-gpt.bin').read_bytes()
        self.b = (SAVED / 'backup-gpt.bin').read_bytes()
        self.lba = 61753344 - len(self.b) // SECTOR

    def test_half_split_preserves_firmware_and_both_copies(self):
        before, _ = validate_pair(self.p, self.b, self.lba)
        p, b, plan = prepare_half(self.p, self.b, self.lba,
                                '61761b39-dd93-4ef7-b5f4-4efbcd9e38e7')
        after, _ = validate_pair(p, b, self.lba)
        self.assertEqual(before['entries'][:22], after['entries'][:22])
        self.assertEqual(before['entries'][22]['partuuid'], after['entries'][22]['partuuid'])
        self.assertEqual(plan['userdata']['end_lba'] + 1, plan['linux_root']['start_lba'])
        self.assertEqual(plan['linux_root']['start_lba'] % 256, 0)
        self.assertLessEqual(abs(plan['userdata']['bytes'] - plan['linux_root']['bytes']), 1048576)
        self.assertFalse(plan['writes_performed'])

    def test_corrupt_header_and_partition_table_rejected(self):
        for offset in (SECTOR + 24, 2 * SECTOR + 128 + 40):
            damaged = bytearray(self.p)
            damaged[offset] ^= 1
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                prepare_half(bytes(damaged), self.b, self.lba,
                             '61761b39-dd93-4ef7-b5f4-4efbcd9e38e7')


if __name__ == '__main__':
    unittest.main()
