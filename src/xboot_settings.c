// SPDX-License-Identifier: GPL-2.0-or-later
#include <env.h>
#include <malloc.h>
#include <stdio.h>
#include <linux/errno.h>
#include <linux/string.h>
#include "xboot_bounds.h"
#include "xboot_menu_canvas.h"
#include "xboot_settings.h"
#include "xboot_state.h"

static bool settings_page;
static char *saved_entries[XB_MAX_ENTRIES], *saved_default, *saved_retry;

bool xb_settings_active(void) { return settings_page; }
bool xb_settings_quiet(void) { return env_get_yesno("xboot_quiet") == 1; }

int xb_settings_default_index(void)
{
	const char *value = env_get("xboot_default");

	if (value && !strcmp(value, "last"))
		value = env_get("xboot_last");
	return value && !strcmp(value, "linux") ? 1 : 0;
}

/* Like GRUB's saved selection: record a verified request, not OS success. */
int xb_settings_record(const char *name)
{
	int ret;
	if (strcmp(name, "android") && strcmp(name, "linux")) return -EINVAL;
	if (env_get_yesno("xboot_remember") != 1) return 0;
	ret = env_set("xboot_last", name);
	if (ret) return ret;
	/* A failed save is visible; only unsafe DMA state prevents OS handoff. */
	xb_state_save();
	return xb_state_safe() ? 0 : -EIO;
}

int xb_settings_delay(void)
{
	const char *p = env_get("xboot_menu_delay");
	int n = 0;

	if (!p || !*p) return 15;
	if (!strcmp(p, "-1")) return -1;
	for (; *p; p++) {
		if (*p < '0' || *p > '9' || n > 360) return 15;
		n = n * 10 + *p - '0';
	}
	return n <= 3600 ? n : 15;
}

/* Quiet affects kernel logging only; preserve console, root and androidboot.*. */
int xb_settings_bootargs(char *args, size_t size)
{
	char *copy, *p, *out;

	if (!xb_settings_quiet()) return 0;
	if (!size || strnlen(args, size) == size) return -E2BIG;
	copy = strdup(args);
	if (!copy) return -ENOMEM;
	out = args;
	for (p = copy; *p;) {
		char *end;
		size_t len;

		while (*p == ' ') p++;
		if (!*p) break;
		end = strchr(p, ' ');
		len = end ? (size_t)(end - p) : strlen(p);
		if ((len == 5 && !strncmp(p, "quiet", len)) ||
		    (len == 5 && !strncmp(p, "debug", len)) ||
		    (len == 15 && !strncmp(p, "ignore_loglevel", len)) ||
		    (len == 14 && !strncmp(p, "initcall_debug", len)) ||
		    (len >= 9 && !strncmp(p, "loglevel=", 9))) {
			p += len;
			continue;
		}
		if (out != args) *out++ = ' ';
		memcpy(out, p, len); out += len; p += len;
	}
	*out = 0;
	free(copy);
	return xb_arg_append(args, size, "quiet loglevel=3", 16) ? 0 : -E2BIG;
}

int xb_settings_close(void)
{
	char key[32];
	int i, ret = 0;

	if (!settings_page) return 0;
	for (i = 0; i < XB_MAX_ENTRIES; i++) {
		snprintf(key, sizeof(key), "bootmenu_%d", i);
		if (env_set(key, saved_entries[i])) ret = -ENOMEM;
		free(saved_entries[i]); saved_entries[i] = NULL;
	}
	if (env_set("bootmenu_default", saved_default)) ret = -ENOMEM;
	if (env_set("bootretry", saved_retry)) ret = -ENOMEM;
	free(saved_default); saved_default = NULL;
	free(saved_retry); saved_retry = NULL;
	settings_page = false;
	return ret;
}

static int save_value(const char *key, char **dest)
{
	const char *value = env_get(key);
	*dest = value ? strdup(value) : NULL;
	return value && !*dest ? -ENOMEM : 0;
}

int xb_settings_open(void)
{
	char key[32];
	int i, ret;

	if (settings_page) return 0;
	for (i = 0; i < XB_MAX_ENTRIES; i++) {
		snprintf(key, sizeof(key), "bootmenu_%d", i);
		ret = save_value(key, &saved_entries[i]);
		if (ret) goto fail;
	}
	ret = save_value("bootmenu_default", &saved_default);
	if (ret) goto fail;
	ret = save_value("bootretry", &saved_retry);
	if (ret) goto fail;
	settings_page = true;
	return 0;
fail:
	for (i = 0; i < XB_MAX_ENTRIES; i++) {
		free(saved_entries[i]); saved_entries[i] = NULL;
	}
	free(saved_default); saved_default = NULL;
	free(saved_retry); saved_retry = NULL;
	return ret;
}

static int set_entry(int index, const char *label, const char *action)
{
	char key[32], value[160];

	snprintf(key, sizeof(key), "bootmenu_%d", index);
	snprintf(value, sizeof(value), "%s=xboot setting %s", label, action);
	return env_set(key, value);
}

int xb_settings_prepare(void)
{
	char label[96], key[32];
	const char *value;
	int i, ret;

	if (!settings_page)
		return env_set("bootmenu_default", xb_settings_default_index() ? "1" : "0");
	if (env_set("bootmenu_default", "0")) return -ENOMEM;
	if (set_entry(0, xb_state_dirty() ? "CHANGES NOT SAVED" : xb_state_available() ?
		      "SAVED ACROSS REBOOTS" : "RAM ONLY - RESET ON REBOOT", "info")) return -ENOMEM;
	value = env_get("xboot_default");
	snprintf(label, sizeof(label), "Default: %s (cycle)",
		 value && !strcmp(value, "last") ? "last choice" :
		 xb_settings_default_index() ? "Linux" : "Android");
	if (set_entry(1, label, "default")) return -ENOMEM;
	snprintf(label, sizeof(label), xb_state_available() ? "Remember last choice: %s" : "Remember choice in RAM: %s",
		 env_get_yesno("xboot_remember") == 1 ? "on" : "off");
	if (set_entry(2, label, "remember")) return -ENOMEM;
	if (xb_settings_delay() < 0)
		snprintf(label, sizeof(label), "Autoboot: disabled (cycle)");
	else
		snprintf(label, sizeof(label), "Autoboot: %d seconds (cycle)", xb_settings_delay());
	if (set_entry(3, label, "delay")) return -ENOMEM;
	snprintf(label, sizeof(label), "Quiet handoff / kernel: %s", xb_settings_quiet() ? "on" : "off");
	if (set_entry(4, label, "quiet")) return -ENOMEM;
	snprintf(label, sizeof(label), "Graphical menu: %s", env_get_yesno("xboot_graphics") == 0 ? "off" : "on");
	if (set_entry(5, label, "graphics") ||
	    set_entry(6, xb_state_available() ? "Reset saved settings" : "Reset session settings", "reset") ||
	    set_entry(7, "Back to boot menu", "back")) return -ENOMEM;
	for (i = 8; i < XB_MAX_ENTRIES; i++) {
		snprintf(key, sizeof(key), "bootmenu_%d", i);
		ret = env_set(key, NULL);
		if (ret) return ret;
	}
	return 0;
}

int xb_settings_action(const char *action)
{
	const char *value;
	int delay;

	if (!settings_page) return -EINVAL;
	if (!strcmp(action, "info")) return 0;
	if (!strcmp(action, "back")) return xb_settings_close();
	if (!strcmp(action, "default")) {
		value = env_get("xboot_default");
		return env_set("xboot_default", value && !strcmp(value, "linux") ? "last" :
			value && !strcmp(value, "last") ? "android" : "linux");
	}
	if (!strcmp(action, "delay")) {
		delay = xb_settings_delay();
		return env_set("xboot_menu_delay", delay < 0 ? "3" : delay < 3 ? "3" :
			delay < 5 ? "5" : delay < 10 ? "10" : delay < 15 ? "15" : "-1");
	}
	if (!strcmp(action, "quiet"))
		return env_set("xboot_quiet", xb_settings_quiet() ? "no" : "yes");
	if (!strcmp(action, "remember"))
		return env_set("xboot_remember", env_get_yesno("xboot_remember") == 1 ? "no" : "yes");
	if (!strcmp(action, "graphics"))
		return env_set("xboot_graphics", env_get_yesno("xboot_graphics") == 0 ? "yes" : "no");
	if (!strcmp(action, "reset")) {
		if (env_set("xboot_default", "android") || env_set("xboot_last", NULL) ||
		    env_set("xboot_menu_delay", "3") || env_set("xboot_quiet", "no") ||
		    env_set("xboot_remember", "no") || env_set("xboot_graphics", "yes")) return -ENOMEM;
		return 0;
	}
	return -EINVAL;
}
