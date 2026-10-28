"""Check actual patched U-Boot read path under normal, error and stuck status."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from keys_patch import patch_spmi_read_timeout, patch_spmi_single_byte, patch_spmi_write_timeout


class SpmiTimeoutTest(unittest.TestCase):
    def test_actual_write_timeout_blocks_further_bus_commands(self):
        source = subprocess.check_output(['git', '-C', ROOT / 'external/u-boot',
                    'show', 'HEAD:drivers/spmi/spmi-msm.c'], text=True)
        actual = patch_spmi_write_timeout(patch_spmi_read_timeout(patch_spmi_single_byte(source)))
        types = actual[actual.index('#define PMIC_ARB_VERSION'):actual.index('static u32 pmic_arb_fmt_cmd_v1(')]
        transfers = actual[actual.index('static u32 pmic_arb_fmt_cmd_v1('):actual.index('static struct dm_spmi_ops msm_spmi_ops')]
        model = (ROOT / 'tests/spmi_single_byte.c').read_text().split('int main(void)')[0]
        model = model.replace('/* ACTUAL_DRIVER_TYPES */', types)
        model = model.replace('/* ACTUAL_DRIVER_TRANSFERS */', transfers)
        model = model.replace('static u32 readl(uintptr_t address)',
                              'static u32 read_status = 1;\nstatic unsigned delays;\n'
                              'static void udelay(unsigned us) { assert(us == 1); delays++; }\n'
                              'static u32 readl(uintptr_t address)')
        model = model.replace('if (reg==SPMI_REG_STATUS) return SPMI_STATUS_DONE;',
                              'if (reg==SPMI_REG_STATUS) return read_status;')
        model += '''
int main(void) {
    struct udevice dev={&priv}; priv.spmi_obs=0x200000; priv.spmi_chnls=0x100000; priv.arb_ver=V5;
    priv.channel_map[0][0xc5]=SPMI_CHANNEL_VALID;
    assert(msm_spmi_write(&dev,0,0xc5,6,0x33)==0 && delays==0 && !priv.bus_stuck);
    read_status=2; assert(msm_spmi_write(&dev,0,0xc5,6,0x44)==-EIO && !priv.bus_stuck);
    read_status=0; assert(msm_spmi_write(&dev,0,0xc5,6,0x55)==-ETIMEDOUT);
    assert(delays==1000 && priv.bus_stuck);
    command_bytes=0; read_status=1;
    assert(msm_spmi_write(&dev,0,0xc5,6,0x66)==-EIO && command_bytes==0);
    assert(msm_spmi_read(&dev,0,0xc5,6)==-EIO && command_bytes==0);
    priv.bus_stuck=false; read_status=0; delays=0;
    assert(msm_spmi_read(&dev,0,0xc5,6)==-ETIMEDOUT && priv.bus_stuck && delays==1000);
    command_bytes=0; read_status=1;
    assert(msm_spmi_write(&dev,0,0xc5,6,0x77)==-EIO && command_bytes==0);
    puts("bounded write and bus lockout after uncertain completion passed");
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix='xboot-spmi-write-timeout-') as temp:
            c = Path(temp) / 'test.c'; exe = Path(temp) / 'test'; c.write_text(model)
            subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror',
                            '-Wno-unused-function', '-fsanitize=address,undefined',
                            '-no-pie', str(c), '-o', str(exe)], check=True)
            subprocess.run([str(exe)], check=True, timeout=5)

    def test_actual_read_completion_is_bounded(self):
        source = subprocess.check_output(['git', '-C', ROOT / 'external/u-boot',
                    'show', 'HEAD:drivers/spmi/spmi-msm.c'], text=True)
        actual = patch_spmi_read_timeout(patch_spmi_single_byte(source))
        types = actual[actual.index('#define PMIC_ARB_VERSION'):actual.index('static u32 pmic_arb_fmt_cmd_v1(')]
        transfers = actual[actual.index('static u32 pmic_arb_fmt_cmd_v1('):actual.index('static struct dm_spmi_ops msm_spmi_ops')]
        model = (ROOT / 'tests/spmi_single_byte.c').read_text().split('int main(void)')[0]
        model = model.replace('/* ACTUAL_DRIVER_TYPES */', types)
        model = model.replace('/* ACTUAL_DRIVER_TRANSFERS */', transfers)
        model = model.replace('static u32 readl(uintptr_t address)',
                              'static u32 read_status = 1;\nstatic unsigned delays;\n'
                              'static void udelay(unsigned us) { assert(us == 1); delays++; }\n'
                              'static u32 readl(uintptr_t address)')
        model = model.replace('if (reg==SPMI_REG_STATUS) return SPMI_STATUS_DONE;',
                              'if (reg==SPMI_REG_STATUS) return read_status;')
        model += '''
int main(void) {
    struct udevice dev={&priv}; priv.spmi_obs=0x200000; priv.arb_ver=V5;
    priv.channel_map[0][0xc5]=SPMI_CHANNEL_VALID; pmic[0xc506]=0x53;
    assert(msm_spmi_read(&dev,0,0xc5,6)==0x53 && delays==0);
    read_status=2; assert(msm_spmi_read(&dev,0,0xc5,6)==-EIO);
    read_status=0; assert(msm_spmi_read(&dev,0,0xc5,6)==-ETIMEDOUT);
    assert(delays==1000); puts("bounded SPMI read success/error/timeout passed");
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix='xboot-spmi-timeout-') as temp:
            c = Path(temp) / 'test.c'; exe = Path(temp) / 'test'
            c.write_text(model)
            subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror',
                            '-Wno-unused-function', '-fsanitize=address,undefined',
                            '-no-pie', str(c), '-o', str(exe)], check=True)
            subprocess.run([str(exe)], check=True, timeout=5)


if __name__ == '__main__':
    unittest.main()
