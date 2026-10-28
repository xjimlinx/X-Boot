"""Test the transformed P0 reservation with fake LMB and FDT inputs."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from p0_patch import patch_lmb_p0

class P0Test(unittest.TestCase):
    def test_existing_flags_and_failure(self):
        src=subprocess.check_output(['git','-C',ROOT/'external/u-boot','show',
                                     'HEAD:lib/lmb.c'],text=True)
        patched=patch_lmb_p0(src)
        helper=patched[patched.index('static int xboot_reserve_op8_p0'):patched.index('\nint lmb_init(void)')]
        model=r'''
#include <stdint.h>
#include <assert.h>
#include <string.h>
typedef uint64_t phys_addr_t; typedef uint64_t phys_size_t;
struct lmb_region { phys_addr_t base; phys_size_t size; unsigned flags; };
struct { struct {struct lmb_region *data; int count;} used_mem; } lmb;
struct {void *fdt_blob;} global; static typeof(global) *gd=&global;
#define IS_ENABLED(x) 1
#define CONFIG_CMD_XBOOT 1
#define LMB_NOOVERWRITE 2
static int different, calls, result;
static int fdt_node_check_compatible(void *f,int n,const char *s) { assert(f && n==0 && !strcmp(s,"oneplus,instantnoodle")); return different; }
static int lmb_reserve(phys_addr_t b,phys_size_t s,int f) { assert(b==0xa1e00000 && s==0x1000 && f==LMB_NOOVERWRITE); calls++; return result; }
'''+helper+r'''
int main(void) {
 struct lmb_region regions[]={{0xa1d00000,0x200000,8}};
 gd->fdt_blob=&global; lmb.used_mem.data=regions; lmb.used_mem.count=1;
 assert(!xboot_reserve_op8_p0() && !calls && regions[0].flags==8);
 regions[0].size=0x1000; result=-17;
 assert(xboot_reserve_op8_p0()==-17 && calls==1);
 different=1; assert(!xboot_reserve_op8_p0() && calls==1);
 different=0; lmb.used_mem.count=0; result=0;
 assert(!xboot_reserve_op8_p0() && calls==2);
 return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix='xboot-p0-lmb-') as temp:
            c=Path(temp)/'test.c'; exe=Path(temp)/'test';c.write_text(model)
            subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror',
                            '-fsanitize=address,undefined','-no-pie',str(c),'-o',str(exe)],check=True)
            subprocess.run([str(exe)],check=True)
