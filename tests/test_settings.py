"""Run native code against host memory mocks; no bootloader or device execution."""
from pathlib import Path
import subprocess
import tempfile
import unittest
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from menu_patch import patch_bootmenu


class SettingsTest(unittest.TestCase):
    def compile_run(self, wrapper, native, marker):
        with tempfile.TemporaryDirectory(prefix="xboot-policy-") as work:
            source, binary = Path(work) / "policy.c", Path(work) / "policy"
            source.write_text((ROOT / "tests" / wrapper).read_text().replace(marker, native))
            subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", "-no-pie", "-I", str(ROOT / "src"),
                            str(source), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_settings_and_quiet_kernel_args(self):
        native = (ROOT / "src/xboot_settings.c").read_text()
        native = "\n".join(line for line in native.splitlines()
                           if not line.startswith("#include <"))
        self.compile_run("settings.c", native, "/* NATIVE_SETTINGS */")

    def test_vendor_reset_and_failed_reset_cleanup(self):
        source = (ROOT / "src/xboot.c").read_text()
        constants = source[source.index("#define XB_PON_BASE"):source.index("#if CONFIG_IS_ENABLED(DM_PMIC)", source.index("#define XB_PON_BASE"))]
        pon = source[source.index("static int xb_pon_spare("):source.index("static void xb_pon_dump(")]
        reboot = source[source.index("static struct udevice *xb_reboot_watchdog("):source.index("/* Read-only capability/state survey")]
        self.compile_run("vendor_reboot.c", constants + pon + reboot, "/* NATIVE_REBOOT */")

    def test_real_menu_patch_honors_default_for_countdown_and_zero_delay(self):
        original = subprocess.check_output(["git", "-C", str(ROOT / "external/u-boot"),
                                            "show", "HEAD:cmd/bootmenu.c"], text=True)
        patched = patch_bootmenu(original)
        start = patched.index('\t{\n\t\tchar key[12];')
        normal = patched[start:patched.index('\txb_menu_begin(', start)]
        start = patched.index('#if IS_ENABLED(CONFIG_CMD_XBOOT)', patched.index('if (delay == 0)'))
        zero = patched[start:patched.index('\t\tif (!option)', start)]
        harness = r'''
#include <assert.h>
#include <stdio.h>
#include <string.h>
#define IS_ENABLED(x) 1
static char selected[12];
static int expected;
static int xb_settings_default_index(void) { return expected; }
static const char *bootmenu_getoption(int index) { assert(index == expected); return "chosen"; }
static void menu_default_set(void *menu, const char *key) { (void)menu; strcpy(selected, key); }
int main(void) {
 struct { int active; } data, *bootmenu = &data;
 void *menu = NULL;
 const char *option;
 for (expected = 0; expected < 2; expected++) {
  data.active = expected;
''' + normal + r'''
  assert(selected[0] == '0' + expected && !selected[1]);
''' + zero + r'''
  assert(!strcmp(option, "chosen"));
 }
 return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="xboot-default-") as work:
            cfile, binary = Path(work) / "default.c", Path(work) / "default"
            cfile.write_text(harness)
            subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                            str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
