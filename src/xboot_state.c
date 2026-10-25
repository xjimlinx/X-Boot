// SPDX-License-Identifier: GPL-2.0-or-later
#include <env.h>
#include <image.h>
#include <stdio.h>
#include <linux/errno.h>
#include "xboot_state.h"
#include "xboot_state_core.h"
#include "xboot_storage.h"
#include "xboot_settings.h"
#include "xboot_bounds.h"

static bool initialized, configured, writable, dirty, inhibited;
static const void *state_fit;
static struct xb_state_binding binding;
static uint8_t current[XB_STATE_BYTES];

bool xb_state_bound(const void *fit)
{
	return fdt_path_offset(fit, "/xboot-settings") >= 0;
}

bool xb_state_available(void) { return configured && writable; }
bool xb_state_dirty(void) { return dirty; }
bool xb_state_safe(void) { return xb_storage_safe(); }
void xb_state_inhibit(bool inhibit) { inhibited = inhibit; }

static const char *state_string(const void *fit, int node, const char *key, int maximum)
{
	int len;
	const char *p = fdt_getprop(fit, node, key, &len);
	return p && len > 1 && len <= maximum && !p[len - 1] &&
	       strnlen(p, len) == (size_t)len - 1 ? p : NULL;
}

static int state_apply(const struct xb_state_values *v)
{
	char delay[16];

	snprintf(delay, sizeof(delay), "%d", v->delay);
	if (env_set("xboot_default", v->default_os == 2 ? "last" : v->default_os ? "linux" : "android") ||
	    env_set("xboot_last", v->last_os ? "linux" : "android") ||
	    env_set("xboot_remember", v->remember ? "yes" : "no") ||
	    env_set("xboot_quiet", v->quiet ? "yes" : "no") ||
	    env_set("xboot_graphics", v->graphics ? "yes" : "no") ||
	    env_set("xboot_menu_delay", delay)) return -ENOMEM;
	return 0;
}

int xb_state_load(const void *fit)
{
	const fdt32_t *inode;
	const uint8_t *id;
	const char *compat;
	struct xb_state_values values = { 0 };
	uint64_t sequence = 0;
	int node, len, ret;

	if (initialized) return fit == state_fit ? 0 : -EPERM;
	initialized = true;
	state_fit = fit;
	node = fdt_path_offset(fit, "/xboot-settings");
	if (node < 0) return 0;
	compat = state_string(fit, node, "compatible", 32);
	binding.uuid = state_string(fit, node, "partuuid", 37);
	binding.label = state_string(fit, node, "partition-label", 32);
	binding.path = state_string(fit, node, "path", 256);
	id = fdt_getprop(fit, node, "file-id", &len);
	if (!compat || strcmp(compat, "xboot,settings-v1") || !binding.uuid ||
	    !binding.label || !binding.path || !id || len != 16) return -EINVAL;
	memcpy(binding.id, id, sizeof(binding.id));
	inode = fdt_getprop(fit, node, "inode", &len);
	if (!inode || len != 4 || !fdt32_to_cpu(*inode) ||
	    fdt32_to_cpu(*inode) > 0x7fffffff) return -EINVAL;
	binding.inode = fdt32_to_cpu(*inode);
	ret = xb_storage_state_io(&binding, current, NULL, -1, 0, &writable);
	if (ret) return ret;
	if (xb_state_choose(current, binding.id, &values, &sequence) < 0) return -EINVAL;
	ret = state_apply(&values);
	if (ret) return ret;
	configured = true;
	printf("X-Boot settings: loaded generation %llu (%s)\n", (u64)sequence,
	       writable ? "writable private state" : "read-only private state");
	return 0;
}

static int state_from_env(struct xb_state_values *values)
{
	const char *p = env_get("xboot_default");

	if (!p) return -EINVAL;
	if (!strcmp(p, "last")) values->default_os = 2;
	else if (!strcmp(p, "android")) values->default_os = 0;
	else if (!strcmp(p, "linux")) values->default_os = 1;
	else return -EINVAL;
	p = env_get("xboot_last");
	if (!p || !strcmp(p, "android")) values->last_os = 0;
	else if (!strcmp(p, "linux")) values->last_os = 1;
	else return -EINVAL;
	values->remember = env_get_yesno("xboot_remember") == 1;
	values->quiet = env_get_yesno("xboot_quiet") == 1;
	values->graphics = env_get_yesno("xboot_graphics") != 0;
	values->delay = xb_settings_delay();
	return xb_state_values_valid(values) ? 0 : -EINVAL;
}

int xb_state_save(void)
{
	struct xb_state_values before = { 0 }, desired = { 0 };
	uint8_t next[XB_STATE_SLOT];
	uint64_t sequence = 0;
	int slot, ret;

	if (!configured || inhibited) return 0; /* explicit embedded rescue never writes */
	ret = state_from_env(&desired);
	if (ret) goto fail;
	if (!writable) { ret = -EROFS; goto fail; }
	/* A prior uncertain flush may have committed: refresh, then write anew. */
	if (dirty) {
		ret = xb_storage_state_io(&binding, current, NULL, -1, 0, &writable);
		if (ret) goto fail;
	}
	if (xb_state_choose(current, binding.id, &before, &sequence) < 0) {
		ret = -EINVAL; goto fail;
	}
	if (!dirty && before.default_os == desired.default_os && before.last_os == desired.last_os &&
	    before.remember == desired.remember && before.quiet == desired.quiet &&
	    before.graphics == desired.graphics && before.delay == desired.delay) return 0;
	slot = xb_state_next(current, binding.id, &desired, next, true);
	if (slot < 0) { ret = -EINVAL; goto fail; }
	ret = xb_storage_state_io(&binding, current, next, slot, sequence, &writable);
	if (ret) goto fail;
	dirty = false;
	return 0;
fail:
	dirty = true;
	printf("X-Boot settings: not saved (%d); session values retained\n", ret);
	return ret;
}

void xb_state_report(void)
{
	struct xb_state_values values = { 0 };
	uint64_t sequence = 0;
	if (!configured) { puts("X-Boot settings: session-only\n"); return; }
	if (xb_state_choose(current, binding.id, &values, &sequence) < 0) {
		puts("X-Boot settings: no valid generation\n"); return;
	}
	printf("X-Boot settings: generation=%llu default=%u last=%u remember=%u delay=%d writable=%u dirty=%u\n",
	       (u64)sequence, values.default_os, values.last_os, values.remember,
	       values.delay, writable, dirty);
}

int xb_state_bootargs(char *args, size_t size)
{
	struct xb_state_values values = { 0 };
	uint64_t sequence = 0;
	char metadata[112];

	if (!configured)
		return xb_arg_append(args, size, "xboot.settings_support=1", 24) ? 0 : -E2BIG;
	if (xb_state_choose(current, binding.id, &values, &sequence) < 0) return -EINVAL;
	snprintf(metadata, sizeof(metadata), "xboot.settings_support=1 xboot.settings_generation=%llu", (u64)sequence);
	return xb_arg_append(args, size, metadata, strlen(metadata)) ? 0 : -E2BIG;
}
