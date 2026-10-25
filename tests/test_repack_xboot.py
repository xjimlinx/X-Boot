"""Host-only backup/repack guards: preserve OS bytes and reject wrong inputs."""
import gzip
import hashlib
from pathlib import Path
import struct
import sys
import tempfile
import unittest

import libfdt

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from formats import boot_v2, make_boot_v2
from repack_xboot import checked_file, header_id, repack, verify_fit


def uboot(size=128):
    raw = bytearray(size)
    struct.pack_into("<IIQQQ", raw, 0, 0x14000018, 0, 0x80000, 8192, 10)
    raw[56:60] = b"ARM\x64"
    struct.pack_into("<QQQQ", raw, 64, 0x80080000, size, size - 16, size + 16)
    return bytes(raw)


def tree():
    f = libfdt.Fdt.create_empty_tree(512)
    f.setprop(0, "compatible", b"oneplus,instantnoodle\0qcom,sm8250\0")
    f.pack()
    return bytes(f.as_bytearray())


def fit():
    f = libfdt.Fdt.create_empty_tree(16384)
    f.setprop_str(0, "xboot,target", "oneplus,instantnoodle")
    f.add_subnode(0, "images")
    f.add_subnode(0, "configurations")
    for name in ("android", "linux"):
        f.add_subnode(f.path_offset("/configurations"), name)
        for key, value in (("xboot,os", name), ("xboot,bootargs", "root=preserve-me")):
            f.setprop_str(f.path_offset("/configurations/" + name), key, value)
        if name == "android":
            f.setprop_str(f.path_offset("/configurations/android"), "xboot,slot", "a")
        for kind, type_, data in (("kernel", "kernel", uboot()),
                                  ("ramdisk", "ramdisk", b"original-" + name.encode()),
                                  ("fdt", "flat_dt", tree())):
            ref = name + "-" + kind
            f.setprop_str(f.path_offset("/configurations/" + name), kind, ref)
            f.add_subnode(f.path_offset("/images"), ref)
            path = "/images/" + ref
            for key, value in (("type", type_), ("arch", "arm64"), ("os", "linux"),
                               ("compression", "none")):
                f.setprop_str(f.path_offset(path), key, value)
            f.setprop(f.path_offset(path), "data", data)
            f.add_subnode(f.path_offset(path), "hash-1")
            f.setprop_str(f.path_offset(path + "/hash-1"), "algo", "sha256")
            f.setprop(f.path_offset(path + "/hash-1"), "value", hashlib.sha256(data).digest())
    f.pack()
    return bytes(f.as_bytearray())


def backup():
    return make_boot_v2(gzip.compress(uboot() + tree(), mtime=0), fit(), tree(), 0x18000184)


class RepackTest(unittest.TestCase):
    def test_bound_selector_changes_only_bindings_and_required_header_fields(self):
        from bind_stores import bind
        selector = bind(fit(), {'linux': {'partuuid': '11111111-2222-4333-8444-555555555555',
                                        'partition-label': 'linux_root',
                                        'path': '/boot/xboot-store/linux.itb'}})
        files, audit = repack(backup(), uboot(160), selector)
        result = boot_v2(files['xboot-test.img'])
        self.assertEqual(result['ramdisk'], selector)
        self.assertEqual(result['dtb'], boot_v2(backup())['dtb'])
        self.assertTrue(audit['selector_binding_replaced'])
        modified = libfdt.Fdt(selector)
        modified.resize(len(selector) + 256)
        for path, key, value in (('/configurations/linux', 'xboot,bootargs', 'changed'),
                                 ('/images/linux-kernel', 'description', 'changed'),
                                 ('/', 'description', 'changed')):
            f = libfdt.Fdt(bytes(modified.as_bytearray()))
            f.setprop_str(f.path_offset(path), key, value)
            f.pack()
            with self.assertRaises(ValueError):
                repack(backup(), uboot(160), bytes(f.as_bytearray()))

    def test_preserves_os_control_and_header_metadata(self):
        source = bytearray(backup())
        args = b"custom=bootarg\0"
        source[64:64 + len(args)] = args
        struct.pack_into("<I", source, 12, 0x90008000)
        files, audit = repack(bytes(source), uboot(160))
        before, after = boot_v2(source), boot_v2(files["xboot-test.img"])
        self.assertEqual(after["ramdisk"], before["ramdisk"])
        self.assertEqual(after["dtb"], before["dtb"])
        self.assertEqual(gzip.decompress(after["kernel"]), uboot(160) + tree())
        self.assertEqual(files["rollback.img"], source)
        expected_header = bytearray(source[:4096])
        struct.pack_into("<I", expected_header, 8, len(after["kernel"]))
        expected_header[576:608] = header_id(after["kernel"], before["ramdisk"], before["dtb"])
        self.assertEqual(files["xboot-test.img"][:4096], expected_header)
        self.assertTrue(audit["os_payloads_byte_identical"])
        self.assertFalse(audit["flash_ready"])

    def test_drops_old_footer_and_keeps_exact_rollback(self):
        source = backup() + bytes(1024) + b"AVBf" + bytes(60)
        files, audit = repack(source, uboot(160))
        self.assertEqual(files["rollback.img"], source)
        self.assertTrue(audit["source_avb_footer_detected"])
        self.assertFalse(audit["avb_footer"])
        self.assertEqual(len(files["xboot-test.img"]), boot_v2(files["xboot-test.img"])["payload_end"])

    def test_rejects_regular_android_boot(self):
        source = make_boot_v2(uboot(), b"ordinary Android ramdisk", tree())
        with self.assertRaises(ValueError):
            repack(source, uboot(160))

    def test_rejects_wrong_binary_or_already_appended_tree(self):
        wrong_base = bytearray(uboot(160))
        struct.pack_into("<Q", wrong_base, 64, 0x40000000)
        wrong_end = bytearray(uboot(160))
        struct.pack_into("<Q", wrong_end, 72, 999999)
        for new in (b"invalid", bytes(wrong_base), bytes(wrong_end), uboot(160) + tree()):
            with self.subTest(new=new[:16]), self.assertRaises(ValueError):
                repack(backup(), new)

    def test_rejects_missing_appended_control_tree(self):
        source = make_boot_v2(gzip.compress(uboot(), mtime=0), fit(), tree())
        with self.assertRaises(ValueError):
            repack(source, uboot(160))

    def test_rejects_corrupted_header_or_truncated_image(self):
        wrong_id = bytearray(backup())
        wrong_id[576] ^= 1
        for source in (bytes(wrong_id), backup()[:-1], backup()[:100]):
            with self.assertRaises(ValueError):
                repack(source, uboot(160))

    def test_rejects_wrong_machine_or_slot(self):
        for path, key, value in (("/", "xboot,target", "other-device"),
                                  ("/configurations/android", "xboot,slot", "z")):
            f = libfdt.Fdt(fit())
            f.resize(f.totalsize() + 512)
            f.setprop_str(f.path_offset(path), key, value)
            f.pack()
            with self.assertRaises(ValueError):
                verify_fit(bytes(f.as_bytearray()))

    def test_rejects_corrupt_ignored_or_external_fit_data(self):
        for path, key, value in (("/images/android-kernel", "data", b"corrupt"),
                                  ("/images/android-kernel", "data-offset", bytes(4)),
                                  ("/images/android-kernel/hash-1", "ignore", b"")):
            f = libfdt.Fdt(fit())
            f.resize(f.totalsize() + 512)
            f.setprop(f.path_offset(path), key, value)
            f.pack()
            with self.assertRaises(ValueError):
                verify_fit(bytes(f.as_bytearray()))

    def test_rejects_changed_input_hash(self):
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp) / "boot.img"
            data = backup()
            p.write_bytes(data)
            self.assertEqual(checked_file(p, hashlib.sha256(data).hexdigest()), data)
            with self.assertRaises(ValueError):
                checked_file(p, "0" * 64)


if __name__ == "__main__":
    unittest.main()
