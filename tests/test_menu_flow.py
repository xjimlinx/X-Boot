"""Execute the real outer menu/input functions with deterministic transports."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class MenuFlowTest(unittest.TestCase):
    def test_repeated_results_do_not_nest_and_arrow_packets_do_not_exit(self):
        source = (ROOT / 'src/xboot.c').read_text()
        start = source.index('static bool xb_menu_running, xb_menu_return;')
        end = source.index('static int xb_check_entries(', start)
        harness = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdarg.h>
#include <stdlib.h>
#include <string.h>
typedef unsigned long ulong;
#define CMD_RET_FAILURE 1
static const char *delay_value;
static int calls, limit, depth, max_depth, schedules;
static const unsigned char *keys;
static ulong now;
static const char *env_get(const char *name) {
 assert(!strcmp(name, "xboot_menu_delay")); return delay_value;
}
#define simple_strtol strtol
static int run_commandf(const char *format, ...);
static void schedule(void) { ++schedules; }
static void udelay(unsigned n) { now += n / 1000; }
static ulong get_timer(ulong base) { return now - base; }
static int tstc(void) { return *keys != 0; }
static int mock_getchar(void) { assert(*keys); return *keys++; }
#define getchar mock_getchar
''' + source[start:end] + r'''
static int run_commandf(const char *format, ...) {
 va_list ap; va_start(ap, format);
 int delay = va_arg(ap, int); va_end(ap);
 assert(!strcmp(format, "bootmenu %d"));
 ++depth; if (depth > max_depth) max_depth = depth;
 assert(xb_menu_loop() == CMD_RET_FAILURE);
 assert(delay == (calls ? -1 : 15));
 xb_menu_return = ++calls < limit;
 --depth; return 0;
}
int main(void) {
 delay_value = "15"; limit = 10000;
 assert(xb_menu_loop() == 0 && calls == limit && max_depth == 1);
 assert(!xb_menu_running && !xb_menu_return);
 calls = 0; limit = 1; delay_value = "999999";
 assert(xb_menu_loop() == 0 && calls == 1);
 keys = (const unsigned char *)"\033[A\033[B\033OA\r\n";
 xb_menu_wait_back(); assert(!*keys);
 keys = (const unsigned char *)"\033"; now = 0;
 xb_menu_wait_back(); assert(now == 50 && schedules > 0);
 keys = (const unsigned char *)"ignored\r\n";
 xb_menu_wait_back(); assert(!*keys);
 return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix='xboot-menu-flow-') as tmp:
            cfile = Path(tmp) / 'flow.c'
            binary = Path(tmp) / 'flow'
            cfile.write_text(harness)
            subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-no-pie', str(cfile),
                            '-o', str(binary)], check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == '__main__':
    unittest.main()
