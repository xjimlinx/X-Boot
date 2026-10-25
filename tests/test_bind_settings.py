"""Settings bindings preserve every OS property and pin one file identity."""
from pathlib import Path
import sys
import unittest

import libfdt

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from bind_settings import bind
from test_repack_xboot import fit, backup, uboot
from repack_xboot import repack, verify_fit
from formats import boot_v2


class BindingTest(unittest.TestCase):
    uuid = '11111111-2222-4333-8444-555555555555'
    metadata = {'file_id': '0123456789abcdef0123456789abcdef', 'inode': 21}

    def test_pins_state_identity_and_repacks_without_touching_fallbacks(self):
        original = fit()
        result = bind(original, self.metadata, self.uuid, 'linux_root', '/boot/xboot-store/xboot.state')
        self.assertEqual(verify_fit(original), verify_fit(result))
        f = libfdt.Fdt(result); node = f.path_offset('/xboot-settings')
        self.assertEqual(bytes(f.getprop(node, 'file-id')), bytes.fromhex(self.metadata['file_id']))
        self.assertEqual(f.getprop(node, 'inode').as_uint32(), 21)
        output, audit = repack(backup(), uboot(160), result)
        self.assertEqual(boot_v2(output['xboot-test.img'])['ramdisk'], result)
        self.assertTrue(audit['os_payloads_byte_identical'])
        with self.assertRaises(ValueError):
            bind(result, self.metadata, self.uuid, 'linux_root', '/boot/xboot-store/xboot.state')

    def test_wrong_identity_inode_or_path_rejected(self):
        for values in ({**self.metadata, 'file_id': '0' * 32},
                       {**self.metadata, 'file_id': 'bad'},
                       {**self.metadata, 'inode': True},
                       {**self.metadata, 'inode': 0},
                       {**self.metadata, 'inode': 0x80000000}):
            with self.assertRaises(ValueError):
                bind(fit(), values, self.uuid, 'linux_root', '/boot/xboot.state')
        for path in ('relative', '/', '/boot/../xboot.state', '/boot//state', '/boot/file;reset'):
            with self.assertRaises(ValueError):
                bind(fit(), self.metadata, self.uuid, 'linux_root', path)


if __name__ == '__main__':
    unittest.main()
