"""Memory-map template rejection must precede generating a control DT."""
from pathlib import Path
import struct
import sys
import unittest

import libfdt

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from package import control_tree


def template(reg, address_cells=2, size_cells=2):
    f = libfdt.Fdt.create_empty_tree(2048)
    f.setprop(0, "compatible", b"oneplus,instantnoodle\0qcom,sm8250\0")
    f.setprop_u32(0, "#address-cells", address_cells)
    f.setprop_u32(0, "#size-cells", size_cells)
    memory = f.add_subnode(0, "memory")
    f.setprop(memory, "reg", reg)
    chosen = f.add_subnode(0, "chosen")
    framebuffer = f.add_subnode(chosen, "framebuffer@9c000000")
    f.setprop_str(framebuffer, "status", "disabled")
    f.pack()
    return bytes(f.as_bytearray())


class ControlTreeTest(unittest.TestCase):
    def test_runtime_ram_map_stays_empty(self):
        original = template(struct.pack(">QQ", 0x80000000, 0))
        result = libfdt.Fdt(control_tree(original, configure_keys=False))
        self.assertEqual(bytes(result.getprop(result.path_offset("/memory"), "reg")),
                         struct.pack(">QQ", 0x80000000, 0))
        # Input blob remains unchanged, including its disabled framebuffer.
        source = libfdt.Fdt(original)
        self.assertEqual(source.getprop(source.path_offset("/chosen/framebuffer@9c000000"),
                                       "status").as_str(), "disabled")

    def test_malformed_or_fixed_memory_rejected(self):
        for reg, address, size in ((b"", 2, 2), (bytes(8), 2, 2), (bytes(16), 2, 2),
                                   (struct.pack(">QQ", 0x80000000, 4096), 2, 2),
                                   (struct.pack(">QQ", 0x80000000, 0), 1, 2),
                                   (struct.pack(">QQ", 0x80000000, 0), 2, 1)):
            with self.subTest(reg=reg, address=address, size=size), self.assertRaises(ValueError):
                control_tree(template(reg, address, size), configure_keys=False)


if __name__ == "__main__":
    unittest.main()
