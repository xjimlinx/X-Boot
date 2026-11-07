"""Host checks for the real menu renderer and pinned hook patch."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from menu_patch import patch_bootmenu, patch_menu_loop, firmware_menu_env


class MenuTest(unittest.TestCase):
    def test_manual_firmware_entry_preserves_all_existing_menu_commands(self):
        before = (ROOT / 'src/xboot.env').read_text()
        after = firmware_menu_env(before)
        self.assertEqual(after.splitlines()[:-1], before.splitlines())
        self.assertEqual(after.splitlines()[-1], 'bootmenu_10=Windows / WinPE=xboot firmware; pause')
        for bad in (after, before.replace('xboot menu\n', 'xboot firmware\n'),
                    before.replace('bootmenu_4=Console', 'bootmenu_4=Other')):
            with self.assertRaises(ValueError):
                firmware_menu_env(bad)

    def test_installed_firmware_entry_preserves_all_existing_menu_commands(self):
        before=(ROOT/'src/xboot.env').read_text()
        after=firmware_menu_env(before,installed=True)
        self.assertEqual(after.splitlines()[:-1],before.splitlines())
        self.assertEqual(after.splitlines()[-1],'bootmenu_10=Windows 11=xboot firmware; pause')
        with self.assertRaises(ValueError):firmware_menu_env(after,installed=True)

    def test_actual_adapter_publishes_only_completed_dirty_regions(self):
        source = (ROOT / "src/xboot_menu.c").read_text()
        source = "\n".join(line for line in source.splitlines()
                           if not line.startswith("#include <"))
        mocks = '''#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "xboot_menu_canvas.h"
#define CONFIG_IS_ENABLED(x) 1
#define UCLASS_VIDEO 1
#define VIDEO_BPP16 4
#define VIDEO_BPP32 5
enum { VIDEO_X8R8G8B8, VIDEO_X8B8G8R8, VIDEO_RGBA8888, VIDEO_X2R10G10B10 };
struct udevice { int unused; };
struct video_priv { int rot, fb_size, line_length, xsize, ysize, bpix, format; void *fb; };
static struct video_priv mock_priv;
static struct udevice mock_device;
static int syncs, damages, fail_alloc, fail_env;
static struct xb_region last_damage;
static char mock_out[64]="serial,vidconsole,usbacm", mock_err[64]="serial,vidconsole,usbacm";
static int env_get_yesno(const char *key) { (void)key; return 1; }
static bool settings_fixture;
static bool xb_settings_active(void) { return settings_fixture; }
static int xb_settings_default_index(void) { return 0; }
static const char *status_fixture;
static struct { const void *fdt_blob; } mock_gd;
#define gd (&mock_gd)
#define DECLARE_GLOBAL_DATA_PTR
static int fdt_path_offset(const void *fdt, const char *path) { (void)fdt; (void)path; return 0; }
static const void *fdt_getprop(const void *fdt, int node, const char *key, int *len) {
 (void)fdt; (void)node; (void)key;
 *len = status_fixture ? strlen(status_fixture) + 1 : 0; return status_fixture;
}
static const char *env_get(const char *key) {
 if (!strcmp(key,"stdout")) return mock_out;
 if (!strcmp(key,"stderr")) return mock_err;
 assert(!strcmp(key,"stdin")); return "serial,button-kbd,usbacm";
}
static int env_set(const char *key, const char *value) {
 if(fail_env) { fail_env=0; return -1; }
 assert(strlen(value)<64);
 if(!strcmp(key,"stdout")) strcpy(mock_out,value);
 else { assert(!strcmp(key,"stderr")); strcpy(mock_err,value); }
 return 0;
}
static int uclass_first_device_err(int n, struct udevice **d) { (void)n; *d=&mock_device; return 0; }
static struct video_priv *dev_get_uclass_priv(struct udevice *d) { (void)d; return &mock_priv; }
static void video_damage(struct udevice *d,int x,int y,int w,int h) {
 (void)d; damages++; last_damage=(struct xb_region){x,y,w,h};
 assert(x>=0 && y>=0 && w>0 && h>0 && x+w<=1080 && y+h<=2400);
}
static void video_sync(struct udevice *d,bool force) { (void)d; assert(force); syncs++; }
static void *mock_malloc(size_t size) { if(fail_alloc) { fail_alloc=0; return NULL; } return malloc(size); }
#define malloc mock_malloc
'''
        harness = mocks + source + "\n" + (ROOT / "tests/menu_present.c").read_text()
        with tempfile.TemporaryDirectory(prefix="xboot-present-") as work:
            cfile, binary = Path(work) / "present.c", Path(work) / "present"
            cfile.write_text(harness)
            subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", "-no-pie", "-O1",
                            "-I", str(ROOT / "src"), str(cfile),
                            str(ROOT / "src/xboot_menu_canvas.c"), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_no_video_result_falls_back_to_text(self):
        source = (ROOT / "src/xboot_menu.c").read_text()
        source = "\n".join(line for line in source.splitlines()
                           if not line.startswith("#include <"))
        harness = "#include <assert.h>\n#define CONFIG_IS_ENABLED(x) 0\n" + source + '''
int main(void) {
 xb_menu_begin(6); xb_menu_frame(0,6); xb_menu_entry(0,"Android",0,6);
 xb_menu_countdown(15); xb_menu_end("Android");
 assert(!xb_menu_result("title","line1","line2",1));
 xb_menu_result_end(); return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="xboot-no-video-") as work:
            cfile, binary = Path(work) / "stub.c", Path(work) / "stub"
            cfile.write_text(harness)
            subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                            "-I", str(ROOT / "src"), str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_output_transport_tokens_are_preserved(self):
        source = (ROOT / "src/xboot_menu.c").read_text()
        helper = source[source.index("static char *without_vidconsole("):
                        source.index("static void sync_frame(")]
        harness = '''#include <assert.h>
#include <stdlib.h>
#include <string.h>
''' + helper + '''
int main(void) {
    char *s = without_vidconsole("serial,vidconsole,usbacm");
    assert(s && !strcmp(s, "serial,usbacm")); free(s);
    s = without_vidconsole("usbacm,serial");
    assert(s && !strcmp(s, "usbacm,serial")); free(s);
    s = without_vidconsole("serial,vidconsole2,vidconsole");
    assert(s && !strcmp(s, "serial,vidconsole2")); free(s);
    s = without_vidconsole("vidconsole,serial");
    assert(s && !strcmp(s, "serial")); free(s);
    assert(!without_vidconsole("vidconsole"));
    assert(!without_vidconsole(NULL));
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="xboot-stdio-") as work:
            cfile = Path(work) / "stdio.c"
            binary = Path(work) / "stdio"
            cfile.write_text(harness)
            subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", "-no-pie",
                            str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_render_bounds_formats_and_return(self):
        with tempfile.TemporaryDirectory(prefix="xboot-menu-") as work:
            binary = Path(work) / "menu"
            subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", "-no-pie", "-O1",
                            "-I", str(ROOT / "src"),
                            str(ROOT / "src/xboot_menu_canvas.c"),
                            str(ROOT / "tests/menu_canvas.c"), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_pinned_patch_and_idle_polling(self):
        original = subprocess.check_output(["git", "-C", str(ROOT / "external/u-boot"),
                                            "show", "HEAD:cmd/bootmenu.c"], text=True)
        patched = patch_bootmenu(original)
        self.assertIn("xb_menu_begin(bootmenu->count)", patched)
        self.assertLess(patched.index("xb_menu_begin(bootmenu->count)"),
                        patched.index("menu_get_choice(menu, &choice)"))
        self.assertLess(patched.index("xb_menu_end(title)"),
                        patched.index("run_command(command, 0)"))
        self.assertIn("cch->shortcut_key = 4", patched)
        self.assertIn('env_set("bootretry", "-1")', patched)
        loop = subprocess.check_output(["git", "-C", str(ROOT / "external/u-boot"),
                                        "show", "HEAD:common/menu.c"], text=True)
        patched_loop = patch_menu_loop(loop)
        self.assertIn("xb_menu_countdown(menu->delay)", patched_loop)
        loop = patched_loop[patched_loop.index("enum bootmenu_key bootmenu_loop("):]
        self.assertIn("schedule();", loop)
        self.assertIn("mdelay(10);", loop)
        with self.assertRaises(ValueError):
            patch_bootmenu(original.replace("\tmenu = entry->menu;\n", ""))

    def test_real_countdown_selects_android_and_input_cancels(self):
        original = subprocess.check_output(["git", "-C", str(ROOT / "external/u-boot"),
                                            "show", "HEAD:common/menu.c"], text=True)
        source = patch_menu_loop(original)
        function = source[source.index("enum bootmenu_key bootmenu_autoboot_loop("):
                          source.index("enum bootmenu_key bootmenu_conv_key(")]
        harness = '''#include <assert.h>
#define IS_ENABLED(x) 1
#define CONFIG_CMD_XBOOT 1
#define ANSI_CURSOR_POSITION ""
#define ANSI_CLEAR_LINE ""
#define printf(...) ((void)0)
enum bootmenu_key { BKEY_NONE, BKEY_SELECT, BKEY_QUIT, BKEY_SHORTCUT };
struct bootmenu_data { int delay, count; };
struct cli_ch_state { int shortcut_key; };
static int ansi, input, polls, elapsed, shown;
static int tstc(void) { return input != 0; }
static int getchar(void) { int ch=input; input=0; return ch; }
static int cli_ch_process(struct cli_ch_state *c, int ch) { (void)c; return ch; }
static int bootmenu_conv_shortcut_key(struct bootmenu_data *m, int ch) {
 (void)m; return ch >= 'a' ? ch-'a'+9 : ch-'1';
}
static void schedule(void) { polls++; }
static void mdelay(int ms) { elapsed += ms; }
static void xb_menu_countdown(int seconds) { shown=seconds; }
''' + function + '''
int main(void) {
 struct bootmenu_data m={15,6}; struct cli_ch_state c={0};
 assert(bootmenu_autoboot_loop(&m,&c)==BKEY_SELECT);
 assert(m.delay==0 && elapsed==15000 && polls==1500 && shown==0);
 m.delay=15; input='c'; elapsed=0; polls=0;
 assert(bootmenu_autoboot_loop(&m,&c)==BKEY_SHORTCUT);
 assert(m.delay==-1 && c.shortcut_key==11 && shown==-1);
 assert(!elapsed && !polls);
 return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="xboot-timer-") as work:
            cfile = Path(work) / "timer.c"
            binary = Path(work) / "timer"
            cfile.write_text(harness)
            subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", "-no-pie",
                            str(cfile), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
