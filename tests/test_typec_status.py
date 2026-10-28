"""Exercise the real restricted command with a fake SPMI bus on the host."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class TypecStatusTest(unittest.TestCase):
    def test_guard_and_reads(self):
        source = (ROOT / 'src/xboot.c').read_text()
        function = source[source.index('static int xb_typec_status(void)'):
                          source.index('\n#endif', source.index('static int xb_typec_status(void)'))]
        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uint8_t u8; typedef uint32_t u32; typedef int ofnode;
struct udevice { int unused; }; static struct udevice bus;
struct global { void *fdt_blob; }; static struct global global; static struct global *gd=&global;
enum { CMD_RET_FAILURE=1, CMD_RET_SUCCESS=0, UCLASS_SPMI=1 };
#define ARRAY_SIZE(a) (sizeof(a)/sizeof((a)[0]))
static int bad_board, bad_node, bad_ee, fail_read, calls;
static int fdt_node_check_compatible(void *f, int n, const char *s) { (void)f; (void)n; assert(!strcmp(s,"oneplus,instantnoodle")); return bad_board; }
static ofnode ofnode_path(const char *s) { assert(!strcmp(s,"/soc@0/spmi@c440000")); return !bad_node; }
static int ofnode_valid(ofnode n) { return n; }
static int ofnode_device_is_compatible(ofnode n,const char *s) { (void)n; assert(!strcmp(s,"qcom,spmi-pmic-arb")); return 1; }
static int ofnode_read_u32(ofnode n,const char *s,u32 *v) { (void)n; assert(!strcmp(s,"qcom,ee")); *v=bad_ee; return 0; }
static int uclass_get_device_by_ofnode(int id, ofnode n, struct udevice **d) { assert(id==UCLASS_SPMI && n); *d=&bus; return 0; }
static int spmi_reg_read(struct udevice *d,int sid,int pid,int off) {
  static const int expected[]={6,8,10,11}; assert(d==&bus && sid==2 && pid==0x15);
  assert(calls<4 && off==expected[calls]); calls++; return calls==fail_read ? -5 : off;
}
'''+function+r'''
int main(void) {
  bad_board=1; assert(xb_typec_status()==1 && calls==0); bad_board=0;
  bad_node=1; assert(xb_typec_status()==1 && calls==0); bad_node=0;
  bad_ee=1; assert(xb_typec_status()==1 && calls==0); bad_ee=0;
  fail_read=2; assert(xb_typec_status()==1 && calls==2);
  calls=0; fail_read=0; assert(xb_typec_status()==0 && calls==4);
  return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix='xboot-typec-') as temp:
            c = Path(temp) / 'test.c'; exe = Path(temp) / 'test'; c.write_text(harness)
            subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror',
                            '-Wno-sign-compare', '-fsanitize=address,undefined', '-no-pie',
                            str(c), '-o', str(exe)], check=True)
            subprocess.run([str(exe)], check=True, timeout=5)
