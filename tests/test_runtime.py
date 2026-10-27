"""Exercise the native early runtime importer with realistic DT layouts."""
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
import sys

import libfdt

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from firmware_format import working_control


def fixture(firmware=False):
    f = libfdt.Fdt.create_empty_tree(32768)
    f.setprop_u32(0, "#address-cells", 2)
    f.setprop_u32(0, "#size-cells", 2)
    f.setprop_str(0, "compatible", "qcom,kona" if firmware else "oneplus,instantnoodle")
    mem = f.add_subnode(0, "memory")
    f.setprop(mem, "reg", struct.pack(">QQQQ", 0x80000000, 0x80000000 if firmware else 0,
                                     0x200000000, 0x100000000 if firmware else 0))
    chosen = f.add_subnode(0, "chosen")
    f.setprop_str(chosen, "stdout-path", "/vendor-console" if firmware else "/mainline-console")
    if firmware:
        f.setprop(chosen, "linux,initrd-start", struct.pack(">Q", 0x201000000))
        f.setprop(chosen, "linux,initrd-end", struct.pack(">Q", 0x201001000))
        f.setprop_str(chosen, "bootargs", "androidboot.verifiedbootstate=orange androidboot.slot_suffix=_a")
    else:
        fb = f.add_subnode(chosen, "framebuffer@9c000000")
        f.setprop(fb, "reg", struct.pack(">QQ", 0x9c000000, 0xc00000))
        for name, value in (("width", 1080), ("height", 2400), ("stride", 4320)):
            f.setprop_u32(fb, name, value)
    reserved = f.add_subnode(0, "reserved-memory")
    f.setprop_u32(reserved, "#address-cells", 2)
    f.setprop_u32(reserved, "#size-cells", 2)
    fb_path = "/reserved-memory/vendor-splash" if firmware else "/reserved-memory/framebuffer@9c000000"
    fb = f.add_subnode(reserved, fb_path.rsplit("/", 1)[1])
    f.setprop(fb, "reg", struct.pack(">QQ", 0x9e000000 if firmware else 0x9c000000, 0xc00000))
    if firmware:
        reserved = f.path_offset("/reserved-memory")
        multi = f.add_subnode(reserved, "firmware-two-ranges")
        f.setprop(multi, "reg", struct.pack(">QQQQ", 0xb0000000, 0x10000, 0xb1000000, 0x20000))
        symbols = f.add_subnode(0, "__symbols__")
        f.setprop_str(symbols, "cont_splash", fb_path)
        blob = f.as_bytearray()
        assert libfdt.fdt_add_mem_rsv(blob, 0xb2000000, 0x30000) == 0
        f = libfdt.Fdt(blob)
    return f


class RuntimeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.TemporaryDirectory(prefix="xboot-runtime-")
        cls.path = Path(cls.work.name)
        cls.binary = cls.path / "merge"
        subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-g",
                        "-fsanitize=address,undefined", "-fno-omit-frame-pointer", "-no-pie",
                        "-I", str(ROOT / "src"), str(ROOT / "tests/runtime_merge.c"),
                        "-lfdt", "-o", str(cls.binary)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.work.cleanup()

    def run_merge(self, firmware, control=None):
        control = control or fixture()
        (self.path / "control.dtb").write_bytes(control.as_bytearray())
        (self.path / "firmware.dtb").write_bytes(firmware.as_bytearray())
        r = subprocess.run([str(self.binary), str(self.path / "control.dtb"),
                            str(self.path / "firmware.dtb")], capture_output=True)
        self.assertEqual(r.stderr, b"")  # Includes all sanitizer diagnostics.
        return r

    def test_runtime_64bit_ram_initrd_reservations_and_panel(self):
        firmware = fixture(True)
        original = bytes(firmware.as_bytearray())
        r = self.run_merge(firmware)
        self.assertEqual(r.returncode, 0)
        f = libfdt.Fdt(r.stdout)
        self.assertEqual(f.getprop(0, "compatible").as_str(), "oneplus,instantnoodle")
        for node, prop in (("/memory", "reg"), ("/chosen", "linux,initrd-start"),
                           ("/chosen", "linux,initrd-end"), ("/chosen", "bootargs")):
            self.assertEqual(bytes(f.getprop(f.path_offset(node), prop)),
                             bytes(firmware.getprop(firmware.path_offset(node), prop)))
        self.assertEqual(f.getprop(f.path_offset("/chosen"), "stdout-path").as_str(), "/mainline-console")
        for node in ("/chosen/framebuffer@9c000000", "/reserved-memory/framebuffer@9c000000"):
            self.assertEqual(bytes(f.getprop(f.path_offset(node), "reg")), struct.pack(">QQ", 0x9e000000, 0xc00000))
        tuples = []
        for i in range(1, 4):
            tuples.append(bytes(f.getprop(f.path_offset(f"/reserved-memory/xboot-abl-reserved-{i}"), "reg")))
        self.assertCountEqual(tuples, [struct.pack(">QQ", 0xb0000000, 0x10000),
                                       struct.pack(">QQ", 0xb1000000, 0x20000),
                                       struct.pack(">QQ", 0x9e000000, 0xc00000)])
        self.assertEqual(f.get_mem_rsv(0), [0xb2000000, 0x30000])
        self.assertEqual(bytes(firmware.as_bytearray()), original)

    def test_invalid_ram_and_fit_ranges_fail(self):
        cases = [("/memory", "reg", struct.pack(">QQ", 0x80000000, 0)),
                 ("/memory", "reg", struct.pack(">QQ", 0xfffffffffffff000, 0x2000)),
                 ("/memory", "reg", bytes(8)),
                 ("/chosen", "linux,initrd-start", struct.pack(">Q", 0x70000000)),
                 ("/chosen", "linux,initrd-end", struct.pack(">Q", 0x210000000)),
                 ("/chosen", "linux,initrd-end", struct.pack(">Q", 0x201000000))]
        for node, prop, value in cases:
            with self.subTest(node=node, prop=prop, value=value):
                f = fixture(True)
                f.setprop(f.path_offset(node), prop, value)
                self.assertEqual(self.run_merge(f).returncode, 1)

    def test_invalid_panel_and_reserved_ranges_fail(self):
        for node, value in (("vendor-splash", struct.pack(">QQ", 0x9e000000, 0x1000)),
                             ("firmware-two-ranges", bytes(8)),
                             ("firmware-two-ranges", struct.pack(">QQ", 0xfffffffffffff000, 0x2000))):
            with self.subTest(node=node):
                f = fixture(True)
                f.setprop(f.path_offset("/reserved-memory/" + node), "reg", value)
                self.assertEqual(self.run_merge(f).returncode, 1)

    def test_no_room_or_unsupported_cells_fail(self):
        control = fixture()
        control.pack()
        self.assertEqual(self.run_merge(fixture(True), control).returncode, 1)
        firmware = fixture(True)
        firmware.setprop_u32(0, "#address-cells", 1)
        self.assertEqual(self.run_merge(firmware).returncode, 1)

    def test_firmware_working_reservations_preserve_early_import_headroom(self):
        original = fixture()
        modified = libfdt.Fdt(working_control(bytes(original.as_bytearray())))
        self.assertGreaterEqual(modified.totalsize(), original.totalsize())
        self.assertEqual(self.run_merge(fixture(True), modified).returncode, 0)
        # Reproduce the first candidate's packaging bug using the actual
        # importer, rather than assuming a static DTS compile implies a boot.
        modified.pack()
        self.assertEqual(self.run_merge(fixture(True), modified).returncode, 1)

    def test_firmware_working_owner_covers_abl_log_without_nomap_alias(self):
        modified = libfdt.Fdt(working_control(bytes(fixture().as_bytearray())))
        firmware = fixture(True)
        node = firmware.add_subnode(firmware.path_offset('/reserved-memory'), 'aboot-log')
        firmware.setprop(node, 'reg', struct.pack('>QQ', 0x9fe00000, 0x200000))
        result = self.run_merge(firmware, modified)
        self.assertEqual(result.returncode, 0)
        merged = libfdt.Fdt(result.stdout)
        node = merged.first_subnode(merged.path_offset('/reserved-memory'))
        count = 0
        while node >= 0:
            try:
                reg = bytes(merged.getprop(node, 'reg'))
                for off in range(0, len(reg), 16):
                    base, size = struct.unpack_from('>QQ', reg, off)
                    if base < 0xa0000000 and base + size > 0x9f800000:
                        count += 1
                        self.assertEqual((base, size), (0x9f800000, 0x800000))
            except libfdt.FdtException:
                pass
            node = merged.next_subnode(node, quiet=(libfdt.NOTFOUND,))
        self.assertEqual(count, 1)

    def test_op8_downstream_splash_label(self):
        firmware = fixture(True)
        symbols = firmware.path_offset("/__symbols__")
        firmware.delprop(symbols, "cont_splash")
        firmware.setprop_str(symbols, "cont_splash_memory", "/reserved-memory/vendor-splash")
        self.assertEqual(self.run_merge(firmware).returncode, 0)

    def test_runtime_ddr_type_and_invalid_cell(self):
        firmware = fixture(True)
        firmware.setprop_u32(firmware.path_offset("/memory"), "ddr_device_type", 7)
        result = self.run_merge(firmware)
        self.assertEqual(result.returncode, 0)
        output = libfdt.Fdt(result.stdout)
        self.assertEqual(bytes(output.getprop(output.path_offset("/memory"), "ddr_device_type")),
                         struct.pack(">I", 7))
        for invalid in (b"", bytes(2), bytes(8)):
            firmware.setprop(firmware.path_offset("/memory"), "ddr_device_type", invalid)
            self.assertEqual(self.run_merge(firmware).returncode, 1)


if __name__ == "__main__":
    unittest.main()
