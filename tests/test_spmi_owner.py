"""Exercise the actual patched U-Boot owner lookup against a fake MMIO table."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from keys_patch import patch_spmi_v5_owner

class OwnerTest(unittest.TestCase):
    def test_actual_v5_and_v7_owner_offset(self):
        original=subprocess.check_output(['git','-C',ROOT/'external/u-boot','show',
                                          'HEAD:drivers/spmi/spmi-msm.c'],text=True)
        actual=patch_spmi_v5_owner(original)
        function=actual[actual.index('static void msm_spmi_channel_map_v5('):actual.index('\nstatic int msm_spmi_probe(')]
        model=r'''
#include <stdint.h>
#include <stdbool.h>
#include <assert.h>
typedef uint8_t u8;
#define V5 5
#define V7 7
#define ARB_CHANNEL_OFFSET(n) (4*(n))
#define SPMI_OWNERSHIP_PERIPH2OWNER(x) ((x)&7)
#define SPMI_CHANNEL_VALID (1u<<30)
#define SPMI_CHANNEL_READ_ONLY (1u<<31)
struct msm_spmi_priv { uintptr_t spmi_cnfg; unsigned arb_ver, owner; uint32_t channel_map[16][256]; };
static uintptr_t last; static uint32_t actual_owner;
static uint32_t readl(uintptr_t addr) { last=addr; return actual_owner; }
'''+function+r'''
int main(void) {
  struct msm_spmi_priv p={.spmi_cnfg=0x100000,.arb_ver=V5,.owner=0};
  actual_owner=2; msm_spmi_channel_map_v5(&p,35,2,0x15);
  assert(last==0x10078c && (p.channel_map[2][0x15]&SPMI_CHANNEL_READ_ONLY));
  actual_owner=0; msm_spmi_channel_map_v5(&p,36,2,0x15);
  assert(last==0x100790 && !(p.channel_map[2][0x15]&SPMI_CHANNEL_READ_ONLY));
  assert((p.channel_map[2][0x15]&0xffff)==36);
  p.arb_ver=V7; msm_spmi_channel_map_v5(&p,37,2,0x17);
  assert(last==0x100094);
  return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix='xboot-spmi-owner-') as d:
            c=Path(d)/'test.c'; exe=Path(d)/'test'; c.write_text(model)
            subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror',
                            '-fsanitize=address,undefined','-no-pie',str(c),'-o',str(exe)],check=True)
            subprocess.run([str(exe)],check=True)
