"""Native checks of the actual PHY resource sequence and register writes."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from phy_patch import patch_snps_resources


class UsbPhyTest(unittest.TestCase):
    def test_actual_resources_precede_reset_and_mmio_with_failure_unwind(self):
        source = subprocess.check_output(['git', '-C', ROOT / 'external/u-boot',
                    'show', 'HEAD:drivers/phy/qcom/phy-qcom-snps-femto-v2.c'], text=True)
        source = patch_snps_resources(source)
        types = source[source.index('#define USB2_PHY_USB_PHY_UTMI_CTRL0'):source.index('/*\n * We should just')]
        functions = source[source.index('static inline void qcom_snps_hsphy_write_mask('):source.index('static struct phy_ops qcom_snps_hsphy_phy_ops')]
        with tempfile.TemporaryDirectory(prefix='xboot-usb-phy-') as temp:
            c = Path(temp) / 'phy.c'; binary = Path(temp) / 'phy'
            c.write_text((ROOT / 'tests/usb_phy.c').read_text()
                         .replace('/* ACTUAL_PHY_TYPES */', types)
                         .replace('/* ACTUAL_PHY_FUNCTIONS */', functions))
            subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-no-pie', str(c), '-o', str(binary)], check=True)
            subprocess.run([str(binary)], check=True, timeout=5)


if __name__ == '__main__':
    unittest.main()
