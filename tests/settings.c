/* SPDX-License-Identifier: GPL-2.0-or-later */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* In-memory environment: no storage, USB, device or boot implementation. */
struct pair { char key[40]; char *value; };
static struct pair vars[64];
static int fail_set;
static const char *env_get(const char *key)
{
	for (int i = 0; i < 64; i++)
		if (!strcmp(vars[i].key, key)) return vars[i].value;
	return NULL;
}
static int env_set(const char *key, const char *value)
{
	if (fail_set) { fail_set = 0; return -ENOMEM; }
	for (int i = 0; i < 64; i++) {
		if (!vars[i].key[0] || !strcmp(vars[i].key, key)) {
			char *copy = value ? strdup(value) : NULL;
			assert(!value || copy);
			free(vars[i].value); vars[i].value = copy;
			strcpy(vars[i].key, key); return 0;
		}
	}
	assert(0); return -ENOMEM;
}
static int env_get_yesno(const char *key)
{
	const char *p = env_get(key);
	return !p ? -1 : !strcmp(p, "yes") ? 1 : 0;
}

static int fail_copy;
static char *mock_strdup(const char *value)
{
	if (fail_copy) { fail_copy = 0; return NULL; }
	return strdup(value);
}
#define strdup mock_strdup

/* NATIVE_SETTINGS */

int main(void)
{
	char args[256], key[32];
	assert(xb_settings_default_index() == 0);
	assert(xb_settings_delay() == 15);
	const char *bad[] = { "", "abc", "3evil", "-2", "3601", "99999999999999999999" };
	for (unsigned i = 0; i < sizeof(bad) / sizeof(bad[0]); i++) {
		env_set("xboot_menu_delay", bad[i]); assert(xb_settings_delay() == 15);
	}
	env_set("xboot_menu_delay", "-1"); assert(xb_settings_delay() == -1);
	env_set("xboot_menu_delay", "0"); assert(xb_settings_delay() == 0);
	env_set("xboot_menu_delay", "3600"); assert(xb_settings_delay() == 3600);
	env_set("xboot_default", "linux"); assert(xb_settings_default_index() == 1);
	env_set("xboot_default", "last"); assert(xb_settings_default_index() == 0);
	env_set("xboot_last", "linux"); assert(xb_settings_default_index() == 1);
	env_set("xboot_last", "bad; command"); assert(xb_settings_default_index() == 0);
	strcpy(args, "root=PARTUUID=test console=ttyMSM0 androidboot.slot_suffix=_a loglevel=8 ignore_loglevel debug initcall_debug quiet");
	char original[256]; strcpy(original, args);
	assert(!xb_settings_bootargs(args, sizeof(args)) && !strcmp(args, original));
	env_set("xboot_quiet", "yes");
	assert(!xb_settings_bootargs(args, sizeof(args)));
	assert(!strcmp(args, "root=PARTUUID=test console=ttyMSM0 androidboot.slot_suffix=_a quiet loglevel=3"));
	assert(!xb_settings_bootargs(args, sizeof(args)));
	assert(!strcmp(args, "root=PARTUUID=test console=ttyMSM0 androidboot.slot_suffix=_a quiet loglevel=3"));
	strcpy(args, "keep"); assert(xb_settings_bootargs(args, 5) == -E2BIG);
	memset(args, 'x', sizeof(args)); assert(xb_settings_bootargs(args, sizeof(args)) == -E2BIG);
	assert(xb_settings_action("quiet") == -EINVAL);
	for (int i = 0; i < XB_MAX_ENTRIES; i++) {
		snprintf(key, sizeof(key), "bootmenu_%d", i);
		env_set(key, i < 10 ? "original=xboot menu" : NULL);
	}
	env_set("bootmenu_default", "1"); env_set("bootretry", "1");
	fail_copy = 1;
	assert(xb_settings_open() == -ENOMEM && !xb_settings_active());
	assert(!strcmp(env_get("bootmenu_0"), "original=xboot menu"));
	assert(!xb_settings_open() && xb_settings_active());
	assert(!xb_settings_open()); /* cannot overwrite the saved main menu */
	assert(!xb_settings_prepare());
	assert(strstr(env_get("bootmenu_0"), "RAM ONLY"));
	assert(!env_get("bootmenu_8") && !env_get("bootmenu_9"));
	assert(!strcmp(env_get("bootmenu_default"), "0"));
	assert(!xb_settings_action("reset"));
	assert(!xb_settings_action("default") && xb_settings_default_index() == 1);
	assert(!xb_settings_action("default") && !strcmp(env_get("xboot_default"), "last"));
	assert(!xb_settings_action("default") && xb_settings_default_index() == 0);
	assert(!xb_settings_action("remember") && env_get_yesno("xboot_remember") == 1);
	assert(!xb_settings_record("linux"));
	env_set("xboot_default", "last"); assert(xb_settings_default_index() == 1);
	assert(xb_settings_record("recovery") == -EINVAL && xb_settings_default_index() == 1);
	assert(!xb_settings_action("remember"));
	assert(!xb_settings_record("android") && xb_settings_default_index() == 1);
	assert(!xb_settings_action("quiet") && xb_settings_quiet());
	assert(!xb_settings_action("graphics") && env_get_yesno("xboot_graphics") == 0);
	assert(!xb_settings_action("delay") && xb_settings_delay() == 5);
	assert(xb_settings_action("garbage") == -EINVAL);
	env_set("bootretry", "-1");
	assert(!xb_settings_action("back") && !xb_settings_active());
	assert(!strcmp(env_get("bootmenu_default"), "1"));
	assert(!strcmp(env_get("bootretry"), "1"));
	for (int i = 0; i < XB_MAX_ENTRIES; i++) {
		snprintf(key, sizeof(key), "bootmenu_%d", i);
		assert(i < 10 ? !strcmp(env_get(key), "original=xboot menu") : !env_get(key));
	}
	assert(!xb_settings_close());
	assert(!xb_settings_open()); fail_set = 1;
	assert(xb_settings_prepare() == -ENOMEM);
	assert(!xb_settings_close() && !xb_settings_active());
	for (int i = 0; i < 64; i++) free(vars[i].value);
	puts("settings policy, bounded quiet args, submenu restore: PASS");
	return 0;
}
