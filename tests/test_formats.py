import gzip
import hashlib
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from formats import arm64_image, boot_v2, dtb, dt_entries, make_boot_v2, newc_entries, replace_init
import libfdt


def image(offset=0x80000, size=128, flags=8):
    blob = bytearray(128)
    struct.pack_into("<QQQ", blob, 8, offset, size, flags)
    blob[56:60] = b"ARM\x64"
    return bytes(blob)


def tree():
    f = libfdt.Fdt.create_empty_tree(512)
    f.setprop_str(0, "compatible", "oneplus,instantnoodle")
    f.pack()
    return bytes(f.as_bytearray())


def cpio_entry(name, payload, mode=0o100755):
    fields = [1, mode, 0, 0, 1, 123, len(payload), 0, 0, 0, 0, len(name) + 1, 0]
    result = b"070701" + b"".join(f"{v:08x}".encode() for v in fields) + name.encode() + b"\0"
    result += bytes(-len(result) % 4)
    result += payload
    result += bytes(-len(result) % 4)
    return result


class FormatsTest(unittest.TestCase):
    def test_boot_roundtrip_and_padding(self):
        boot = make_boot_v2(image(), b"ramdisk", tree())
        parts = boot_v2(boot)
        self.assertEqual(parts["kernel"], image())
        self.assertEqual(parts["ramdisk"], b"ramdisk")
        self.assertEqual(parts["dtb"], tree())
        self.assertEqual(parts["page_size"], 4096)

    def test_boot_os_metadata_for_keymaster(self):
        encoded = 0x18000184  # Vendor input: Android 12.0.0, patch 2024-04.
        boot = make_boot_v2(image(), b"ramdisk", tree(), os_version=encoded)
        self.assertEqual(struct.unpack_from("<I", boot, 44)[0], encoded)
        self.assertEqual(boot_v2(boot)["os_version"], encoded)
        self.assertEqual(boot_v2(make_boot_v2(image(), b"r", tree()))["os_version"], 0)
        for invalid in (-1, 1 << 32, "12"):
            with self.assertRaises(ValueError):
                make_boot_v2(image(), b"r", tree(), os_version=invalid)

    def test_boot_unsupported_headers(self):
        boot = bytearray(make_boot_v2(image(), b"r", tree()))
        for version in (0, 1, 3, 4, 99):
            struct.pack_into("<I", boot, 40, version)
            with self.assertRaises(ValueError):
                boot_v2(boot)

    def test_boot_corrupted_extent(self):
        boot = bytearray(make_boot_v2(image(), b"r", tree()))
        struct.pack_into("<I", boot, 8, 0xffffffff)
        with self.assertRaises(ValueError):
            boot_v2(boot)

    def test_boot_truncation(self):
        boot = make_boot_v2(image(), b"r", tree())
        for end in (0, 8, 1659, 4096, 4097, 8193):
            with self.subTest(end=end), self.assertRaises(ValueError):
                boot_v2(boot[:end])

    def test_arm64_gzip(self):
        raw, info = arm64_image(gzip.compress(image(), mtime=0))
        self.assertEqual(raw, image())
        self.assertEqual(info["text_offset"], 0x80000)
        self.assertEqual(info["compression"], "gzip")

    def test_arm64_invalid(self):
        for data in (b"invalid", image(size=0), image(size=64), image(offset=1),
                     image(offset=0xffffffff), image(flags=1), image(flags=0)):
            with self.subTest(data=data[:16]), self.assertRaises(ValueError):
                arm64_image(data)

    def test_dtb_collection(self):
        self.assertEqual(dt_entries(tree() + tree() + bytes(32)), [tree(), tree()])

    def test_dtbo_bounds(self):
        blob = tree()
        table = struct.pack(">8I", 0xd7b7ab1e, 64 + len(blob), 32, 32, 1, 32, 4096, 0)
        table += struct.pack(">8I", len(blob), 64, 0, 0, 0, 0, 0, 0) + blob
        self.assertEqual(dt_entries(table), [blob])
        for pos, val in ((4, 0xffffffff), (16, 9999), (20, 0xfffffff0), (36, 4)):
            corrupt = bytearray(table)
            struct.pack_into(">I", corrupt, pos, val)
            with self.subTest(pos=pos), self.assertRaises(ValueError):
                dt_entries(corrupt)

    def test_invalid_dtb(self):
        for data in (b"invalid", tree()[:20], tree()[:-1]):
            with self.assertRaises(ValueError):
                dtb(data)

    def test_init_replacement_is_reproducible(self):
        archive = cpio_entry("init", b"old") + cpio_entry("bin/keep", b"unchanged") + cpio_entry("TRAILER!!!", b"")
        out = replace_init(gzip.compress(archive), b"new-init")
        files = {name: (fields, payload) for name, fields, payload in newc_entries(gzip.decompress(out))}
        self.assertEqual(files["init"][1], b"new-init")
        self.assertEqual(files["init"][0][1], 0o100755)
        self.assertEqual(files["bin/keep"][1], b"unchanged")
        self.assertEqual(out, replace_init(gzip.compress(archive), b"new-init"))

    def test_cpio_duplicates_and_traversal(self):
        for archive in (cpio_entry("init", b"x") + cpio_entry("./init", b"y") + cpio_entry("TRAILER!!!", b""),
                        cpio_entry("../init", b"x") + cpio_entry("TRAILER!!!", b""),
                        cpio_entry("init", b"x")[:-1]):
            with self.assertRaises(ValueError):
                list(newc_entries(archive))

    def test_cpio_rejects_symlink_init_and_missing_init(self):
        for archive in (cpio_entry("init", b"bin/sh", 0o120777) + cpio_entry("TRAILER!!!", b""),
                        cpio_entry("TRAILER!!!", b"")):
            with self.assertRaises(ValueError):
                replace_init(gzip.compress(archive), b"new")

    def test_cpio_rejects_alias_overwriting_replaced_init(self):
        for alias in ("././init", ".//init", "init/."):
            archive = cpio_entry("init", b"old") + cpio_entry(alias, b"unsafe") + cpio_entry("TRAILER!!!", b"")
            with self.subTest(alias=alias), self.assertRaises(ValueError):
                replace_init(gzip.compress(archive), b"safe")

    def test_cpio_replaces_canonical_init(self):
        archive = cpio_entry("././init", b"old") + cpio_entry("TRAILER!!!", b"")
        output = replace_init(gzip.compress(archive), b"safe")
        self.assertEqual(next(newc_entries(gzip.decompress(output)))[2], b"safe")

    def test_cpio_rejects_hard_linked_init(self):
        entry = bytearray(cpio_entry("init", b"old"))
        entry[38:46] = b"00000002"  # c_nlink
        archive = entry + cpio_entry("TRAILER!!!", b"")
        with self.assertRaises(ValueError):
            replace_init(gzip.compress(archive), b"safe")


if __name__ == "__main__":
    unittest.main()
