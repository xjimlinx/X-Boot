#!/usr/bin/env python3
"""Small, checked hook patch against the pinned bootmenu source.

Build integration copies xboot_menu.[ch] and xboot_menu_canvas.[ch] into cmd/,
links xboot_menu.o + xboot_menu_canvas.o under CONFIG_CMD_XBOOT, and applies
patch_bootmenu() to pristine HEAD:cmd/bootmenu.c. No generated source edits.
"""


def firmware_menu_env(source, installed=False):
    """Append the explicit firmware entry without renumbering other entries."""
    lines = source.splitlines()
    if any(line.startswith('bootmenu_10=') for line in lines):
        raise ValueError('Windows menu slot already occupied')
    expected = ('bootmenu_0=X-Boot - Android / XeinOS=xboot boot android; pause',
                'bootmenu_1=X-Boot - Linux / Arch Linux ARM=xboot boot linux; pause',
                'bootmenu_4=Console=xboot menu-console',
                'bootmenu_9=Settings=xboot settings',
                'menucmd=setenv bootcmd run menucmd; xboot menu')
    if any(lines.count(line) != 1 for line in expected):
        raise ValueError('Normal menu/OS/rescue/settings contract changed')
    label='Windows 11' if installed else 'Windows / WinPE'
    return source.rstrip('\n') + f'\nbootmenu_10={label}=xboot firmware; pause\n'


def patch_bootmenu(source):
    def replace(before, after):
        nonlocal source
        if source.count(before) != 1:
            raise ValueError("pinned X-Boot menu patch anchor changed: " + before[:70])
        source = source.replace(before, after)

    replace('#include <linux/string.h>',
            '#include <linux/string.h>\n#if IS_ENABLED(CONFIG_CMD_XBOOT)\n#include "xboot_menu.h"\n#endif')
    # Upstream cleanup also evaluates cmd_ret on the console/quit path.
    replace('\tint cmd_ret;\n', '\tint cmd_ret = CMD_RET_SUCCESS;\n')
    replace('puts("*** U-Boot Boot Menu ***")', 'puts("*** X-Boot ***")')
    replace('\tint reverse = (entry->menu->active == entry->num);',
            '\tint reverse = (entry->menu->active == entry->num);\n'
            '#if IS_ENABLED(CONFIG_CMD_XBOOT)\n'
            '\txb_menu_entry(entry->num, entry->title, entry->menu->active, entry->menu->count);\n'
            '#endif')
    replace('\tmenu = entry->menu;\n',
            '\tmenu = entry->menu;\n#if IS_ENABLED(CONFIG_CMD_XBOOT)\n'
            '\txb_menu_frame(menu->active, menu->count);\n#endif\n')
    replace('\tmenu_default_set(menu, "0");\n',
            '#if IS_ENABLED(CONFIG_CMD_XBOOT)\n'
            '\t{\n\t\tchar key[12];\n'
            '\t\tsnprintf(key, sizeof(key), "%d", bootmenu->active);\n'
            '\t\tmenu_default_set(menu, key);\n\t}\n'
            '\txb_menu_begin(bootmenu->count);\n'
            '#else\n\tmenu_default_set(menu, "0");\n#endif\n')
    # Upstream delay=0 bypasses menu_create and always boots entry zero.
    replace('\t\toption = bootmenu_getoption(0);\n',
            '#if IS_ENABLED(CONFIG_CMD_XBOOT)\n'
            '\t\toption = bootmenu_getoption(xb_settings_default_index());\n'
            '#else\n\t\toption = bootmenu_getoption(0);\n#endif\n')
    replace('#include "xboot_menu.h"',
            '#include "xboot_menu.h"\n#include "xboot_settings.h"')
    replace('\tif (title && command) {\n',
            '#if IS_ENABLED(CONFIG_CMD_XBOOT)\n\txb_menu_end(title);\n#endif\n'
            '\tif (title && command) {\n')
    replace('\t\tcase BKEY_SHORTCUT:\n',
            '\t\tcase BKEY_SHORTCUT:\n#if IS_ENABLED(CONFIG_CMD_XBOOT)\n'
            '\t\t\t/* c/C is the explicit rescue-console entry, without ENTER. */\n'
            '\t\t\tif (cch->shortcut_key == 11 && menu->count > 5 && !xb_settings_active())\n'
            '\t\t\t\tcch->shortcut_key = 4;\n#endif\n')
    # Escape, Ctrl-C and 0 reach upstream's final console entry; prevent
    # CONFIG_BOOT_RETRY from sending that rescue console straight back to menu.
    replace('\t\tcase BKEY_QUIT:\n',
            '\t\tcase BKEY_QUIT:\n#if IS_ENABLED(CONFIG_CMD_XBOOT)\n'
            '\t\t\tenv_set("bootretry", "-1");\n#endif\n')
    replace('\t\tif (iter->num == iter->menu->count - 1) {\n',
            '\t\tif (iter->num == iter->menu->count - 1) {\n'
            '#if IS_ENABLED(CONFIG_CMD_XBOOT)\n'
            '\t\t\tenv_set("bootretry", "-1");\n#endif\n')
    replace('\t\t\tmenu->active = cch->shortcut_key < 0 ? menu->count - 1 :\n',
            '#if IS_ENABLED(CONFIG_CMD_XBOOT)\n'
            '\t\t\tif (cch->shortcut_key < 0)\n\t\t\t\tenv_set("bootretry", "-1");\n#endif\n'
            '\t\t\tmenu->active = cch->shortcut_key < 0 ? menu->count - 1 :\n')
    return source


def patch_menu_loop(source):
    """Render existing upstream countdown; keep schedule()/10ms USB polling."""
    changes = [
        ('#include "menu.h"', '#include "menu.h"\n#if IS_ENABLED(CONFIG_CMD_XBOOT)\n#include "../cmd/xboot_menu.h"\n#endif'),
        ('\t\tprintf("Hit any key to stop autoboot: %d ", menu->delay);',
         '#if IS_ENABLED(CONFIG_CMD_XBOOT)\n\t\txb_menu_countdown(menu->delay);\n#endif\n'
         '\t\tprintf("Hit any key to stop autoboot: %d ", menu->delay);'),
        ('\tif (menu->delay == 0)\n\t\tkey = BKEY_SELECT;\n',
         '#if IS_ENABLED(CONFIG_CMD_XBOOT)\n\txb_menu_countdown(menu->delay);\n#endif\n'
         '\tif (menu->delay == 0)\n\t\tkey = BKEY_SELECT;\n'),
    ]
    for before, after in changes:
        if source.count(before) != 1:
            raise ValueError("pinned X-Boot countdown patch anchor changed: " + before[:70])
        source = source.replace(before, after)
    return source
