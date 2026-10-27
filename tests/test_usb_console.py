"""Host-only regression tests for actual ACM code and U-Boot-only USB DTB."""
from pathlib import Path
import os
import pty
import subprocess
import sys
import tempfile
import unittest
import libfdt

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from usb_console import patch_usb_acm, patch_dwc3_qscratch, set_usb_console_tree
from usb_terminal import open_port, send, discover_ports


class UsbConsoleTest(unittest.TestCase):
    def test_discovery_distinguishes_uboot_from_arch_with_same_usb_ids(self):
        with tempfile.TemporaryDirectory(prefix='xboot-usb-discovery-') as temp:
            base = Path(temp)
            sys_tty = base / 'tty'
            sys_tty.mkdir()
            for index, product in enumerate(('X-Boot USB command console', 'X-Boot Arch Linux ARM')):
                device = base / ('device' + str(index))
                device.mkdir()
                (device / 'idVendor').write_text('0525\n')
                (device / 'idProduct').write_text('a4a7\n')
                (device / 'product').write_text(product + '\n')
                tty = sys_tty / ('ttyACM' + str(index))
                tty.mkdir()
                (tty / 'device').symlink_to(device)
            self.assertEqual(discover_ports(sys_tty, base / 'dev'), [base / 'dev/ttyACM0'])

    def test_acm_no_host_or_stalled_host_never_blocks_menu(self):
        upstream = subprocess.check_output(['git', '-C', ROOT / 'external/u-boot',
                    'show', 'HEAD:drivers/usb/gadget/f_acm.c'], text=True)
        source = patch_usb_acm(upstream)
        handshake = source[source.index('static void xboot_acm_set_handshake('):source.index('static int acm_setup(')]
        callbacks = source[source.index('static void acm_tx_complete('):source.index('static struct usb_request *acm_start_ep(')]
        tx = source[source.index('static void __acm_tx('):source.index('static int acm_add(')]
        stdio = source[source.index('static int xboot_acm_stop_result;'):source.index('int drv_usbacm_init(')]
        wrapper = (ROOT / 'tests/usb_acm.c').read_text()
        with tempfile.TemporaryDirectory(prefix='xboot-usb-') as temp:
            c = Path(temp) / 'acm.c'
            c.write_text(wrapper.replace('/* ACTUAL_ACM_CODE */', handshake + callbacks + tx + stdio))
            binary = Path(temp) / 'acm'
            subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror',
                '-fsanitize=address,undefined', '-no-pie', str(c), '-o', str(binary)], check=True)
            subprocess.run([str(binary)], timeout=5, check=True)

    def test_qscratch_dump_is_read_only_and_restore_masks_only_console_bits(self):
        upstream = subprocess.check_output(['git', '-C', ROOT / 'external/u-boot',
                    'show', 'HEAD:drivers/usb/dwc3/dwc3-generic.c'], text=True)
        source = patch_dwc3_qscratch(upstream)
        start = source.index('static struct {\n\tvoid __iomem *base;')
        end = source.index('#endif', source.index('int xboot_usb_qscratch_state(bool restore)\n{', start))
        actual = source[start:end].replace('__iomem ', '')
        # The handoff helpers precede this existing QSCRATCH helper. Exercise
        # them separately; keep this harness focused on the original operation.
        a = actual.index('bool xboot_usb_fw_handoff_active(void);')
        b = actual.index('int xboot_usb_qscratch_state(bool restore);', a)
        actual = actual[:a] + actual[b:]
        actual = 'static bool xboot_fw_usb_hold;\n' + actual
        wrapper = (ROOT / 'tests/usb_qscratch.c').read_text()
        with tempfile.TemporaryDirectory(prefix='xboot-qscratch-') as temp:
            c = Path(temp) / 'qs.c'
            c.write_text(wrapper.replace('/* ACTUAL_QSCRATCH_HELPER */', actual))
            binary = Path(temp) / 'qs'
            subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror',
                '-fsanitize=address,undefined', '-no-pie', str(c), '-o', str(binary)], check=True)
            subprocess.run([str(binary)], timeout=5, check=True)

    def test_usb_tree_sets_peripheral_and_removes_unsupported_usb3(self):
        f = libfdt.Fdt.create_empty_tree(8192)
        soc = f.add_subnode(0, 'soc@0')
        f.add_subnode(soc, 'phy@88e3000')
        phy = f.path_offset('/soc@0/phy@88e3000')
        f.setprop(phy, 'phandle', (123).to_bytes(4, 'big'))
        soc = f.path_offset('/soc@0')
        f.add_subnode(soc, 'usb@a6f8800')
        glue = f.path_offset('/soc@0/usb@a6f8800')
        f.add_subnode(glue, 'usb@a600000')
        original = bytes(f.as_bytearray())
        set_usb_console_tree(f)
        n = f.path_offset('/soc@0/usb@a6f8800/usb@a600000')
        self.assertEqual(f.getprop(n, 'dr_mode').as_str(), 'peripheral')
        self.assertEqual(f.getprop(n, 'maximum-speed').as_str(), 'high-speed')
        self.assertEqual(f.getprop(n, 'phy-names').as_str(), 'usb2-phy')
        self.assertEqual(bytes(f.getprop(n, 'phys')), (123).to_bytes(4, 'big'))
        # Original source/payload tree is independent of the modified control FDT.
        untouched = libfdt.Fdt(original)
        self.assertLess(untouched.getprop(untouched.path_offset('/soc@0/usb@a6f8800/usb@a600000'),
                                        'dr_mode', quiet=(libfdt.NOTFOUND,)), 0)

    def test_host_console_preserves_raw_command_bytes(self):
        master, slave = pty.openpty()
        fd = open_port(os.ttyname(slave))
        try:
            send(fd, b'5xboot check\r')
            self.assertEqual(os.read(master, 1024), b'5xboot check\r')
            os.write(master, b'X-Boot> \x1b[31mready\r\n')
            self.assertEqual(os.read(fd, 1024), b'X-Boot> \x1b[31mready\r\n')
        finally:
            os.close(fd); os.close(master); os.close(slave)


if __name__ == '__main__':
    unittest.main()
