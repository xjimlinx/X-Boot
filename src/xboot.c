// SPDX-License-Identifier: GPL-2.0-or-later
/* X-Boot: a read-only, second-stage Linux/Android boot manager. */
#include <bootm.h>
#include <command.h>
#include <cyclic.h>
#include <env.h>
#include <wdt.h>
#include <fdt_support.h>
#include <gzip.h>
#include <image.h>
#include <lmb.h>
#include <malloc.h>
#include <mapmem.h>
#include <stdio_dev.h>
#include <sysreset.h>
#include <time.h>
#include <video.h>
#include <dm.h>
#include <dm/device-internal.h>
#include <dm/uclass.h>
#include <dm/uclass-internal.h>
#include <dm/ofnode.h>
#include <power/pmic.h>
#include <spmi/spmi.h>
#include <asm/global_data.h>
#include <asm/io.h>
#include <asm/unaligned.h>
#include <linux/sizes.h>
#include <linux/delay.h>
#include "xboot_bounds.h"
#include "xboot_ddr.h"
#include "xboot_keys.h"
#include "xboot_menu.h"
#include "xboot_settings.h"
#include "xboot_state.h"
#include "xboot_usb_state.h"
#include "xboot_storage.h"

DECLARE_GLOBAL_DATA_PTR;

#define XB_MAX_BUNDLE (SZ_64M + SZ_32M)
#define XB_ARGS 4096
#define XB_FDT_PAD SZ_64K

struct xb_entry {
	const void *kernel, *ramdisk, *fdt;
	size_t kernel_len, ramdisk_len, fdt_len;
	const char *args, *slot;
	bool gzip;
};

static bool xb_reset_pending;

#if CONFIG_IS_ENABLED(XBOOT_FIRMWARE) && CONFIG_IS_ENABLED(SPMI)
/* RAM-trial diagnostic only: no PMIC writes, role changes or power control. */
static int xb_typec_status(void)
{
	static const u8 offsets[] = { 0x06, 0x08, 0x0a, 0x0b };
	struct udevice *bus;
	ofnode node;
	u32 ee;
	int ret, i;

	if (fdt_node_check_compatible(gd->fdt_blob, 0, "oneplus,instantnoodle"))
		return CMD_RET_FAILURE;
	node = ofnode_path("/soc@0/spmi@c440000");
	if (!ofnode_valid(node) ||
	    !ofnode_device_is_compatible(node, "qcom,spmi-pmic-arb") ||
	    ofnode_read_u32(node, "qcom,ee", &ee) || ee != 0)
		return CMD_RET_FAILURE;
	ret = uclass_get_device_by_ofnode(UCLASS_SPMI, node, &bus);
	if (ret) {
		printf("Type-C SPMI bus unavailable: %d\n", ret);
		return CMD_RET_FAILURE;
	}
	for (i = 0; i < ARRAY_SIZE(offsets); i++) {
		ret = spmi_reg_read(bus, 2, 0x15, offsets[i]);
		if (ret < 0) {
			printf("Type-C status %02x read failed: %d\n", offsets[i], ret);
			return CMD_RET_FAILURE;
		}
		printf("Type-C status %02x=%02x\n", offsets[i], ret);
	}
	puts("Type-C status: sequential sample, not an atomic snapshot\n");
	return CMD_RET_SUCCESS;
}
#endif

/* Stop gadget DMA before handing hardware ownership to the selected kernel. */
static int xb_usb_stop(void)
{
	struct stdio_dev *acm;
	int ret;

	if (!IS_ENABLED(CONFIG_USB_FUNCTION_ACM))
		return 0;
	puts("X-Boot USB stage 1: detach stdin; retain screen console\n");
	if (env_set("stdin", "serial,button-kbd"))
		return -ENOMEM;
	puts("X-Boot USB stage 2: detach stdout; retain screen console\n");
	if (env_set("stdout", "serial,vidconsole"))
		return -ENOMEM;
	puts("X-Boot USB stage 3: detach stderr; stop gadget + UDC\n");
	if (env_set("stderr", "serial,vidconsole"))
		return -ENOMEM;
	/* Console mux usually called stop upon removing its last reference. */
	acm = stdio_get_by_name("usbacm");
	if (acm && acm->priv && acm->stop) {
		ret = acm->stop(acm);
		if (ret)
			return ret;
	}
	ret = xboot_usb_acm_last_stop();
	printf("X-Boot USB stage 4: gadget + UDC stop returned %d\n", ret);
	if (ret)
		return ret;
	ret = xboot_usb_qscratch_state(true);
	if (ret)
		return ret;
	puts("X-Boot USB stage 5: USB handoff preparation complete\n");
	return 0;
}

static void xb_usb_resume(void)
{
	if (!IS_ENABLED(CONFIG_USB_FUNCTION_ACM))
		return;
	env_set("stdin", "serial,button-kbd,usbacm");
	env_set("stdout", "serial,vidconsole,usbacm");
	env_set("stderr", "serial,vidconsole,usbacm");
}

static const char *xb_string(const void *fdt, int node, const char *key)
{
	int len;
	const char *str = fdt_getprop(fdt, node, key, &len);

	/* Exactly one bounded string, no lists or missing terminator. */
	if (!str || len < 1 || str[len - 1] || strnlen(str, len) != len - 1)
		return NULL;
	return str;
}

static bool xb_ram(ulong addr, ulong len)
{
	int i;

	if (!len || addr + len < addr)
		return false;
	for (i = 0; i < CONFIG_NR_DRAM_BANKS; i++) {
		phys_addr_t base = gd->bd->bi_dram[i].start;
		phys_size_t size = gd->bd->bi_dram[i].size;

		if (size && addr >= base && addr - base < size && len <= size - (addr - base))
			return true;
	}
	return false;
}

static ulong xb_cell(const void *fdt, int node, const char *name)
{
	int len;
	const void *prop = fdt_getprop(fdt, node, name, &len);

	if (!prop)
		return 0;
	if (len == 8)
		return get_unaligned_be64(prop);
	if (len == 4)
		return get_unaligned_be32(prop);
	return 0;
}

static int xb_bundle(const void **fit, ulong *size)
{
	ulong addr = env_get_hex("xboot_addr", 0);
	const char *target;
	struct lmb *lmb = lmb_get();
	struct lmb_region *regions = lmb->used_mem.data;
	static ulong pinned_addr, pinned_size;
	bool reserved = false;
	int chosen = fdt_path_offset(gd->fdt_blob, "/chosen");
	ulong start = xb_cell(gd->fdt_blob, chosen, "linux,initrd-start");
	ulong end = xb_cell(gd->fdt_blob, chosen, "linux,initrd-end");
	int i;

	*size = env_get_hex("xboot_size", 0);
	if (*size < sizeof(struct fdt_header) || *size > XB_MAX_BUNDLE ||
	    !xb_ram(addr, *size)) {
		puts("X-Boot: bundle range is missing or outside RAM\n");
		return -EINVAL;
	}
	/* Check accessibility before reading any bytes from the candidate FIT. */
	for (i = 0; i < lmb->used_mem.count; i++) {
		phys_addr_t base = regions[i].base;
		phys_size_t len = regions[i].size;

		if (addr >= base && addr - base < len && *size <= len - (addr - base) &&
		    regions[i].flags == LMB_NOOVERWRITE &&
		    ((addr == pinned_addr && *size == pinned_size) ||
		     (addr == start && end > start && *size == end - start))) {
			reserved = true;
			continue;
		}
		if (addr < base + len && base < addr + *size) {
			puts("X-Boot: bundle overlaps allocated/reserved memory\n");
			return -EINVAL;
		}
	}
	*fit = map_sysmem(addr, *size);
	if (fdt_check_full(*fit, *size) || fdt_totalsize(*fit) > *size ||
	    fit_check_format(*fit, *size)) {
		puts("X-Boot: invalid or truncated FIT\n");
		return -EINVAL;
	}
	target = xb_string(*fit, 0, "xboot,target");
	if (!target || strcmp(target, IS_ENABLED(CONFIG_XBOOT_QEMU_TEST) ?
			       "qemu,virt" : "oneplus,instantnoodle")) {
		puts("X-Boot: bundle target mismatch\n");
		return -EINVAL;
	}
	if (!IS_ENABLED(CONFIG_XBOOT_QEMU_TEST) &&
	    fdt_node_check_compatible(gd->fdt_blob, 0, "oneplus,instantnoodle")) {
		puts("X-Boot: control DT is not OnePlus 8\n");
		return -EINVAL;
	}
	/* Pin the source for the entire menu lifetime, including manually loaded FITs. */
	if (!reserved) {
		phys_addr_t reserve = addr;

		if (lmb_alloc_mem(LMB_MEM_ALLOC_ADDR, 0, &reserve, *size, LMB_NOOVERWRITE))
			return -ENOMEM;
	}
	pinned_addr = addr;
	pinned_size = *size;
	return 0;
}

static int xb_part(const void *fit, int conf, const char *key, const char *type,
		   const void **data, size_t *len)
{
	int node, hash, hashes = 0;
	const char *str;

	node = fit_conf_get_prop_node(fit, conf, key, IH_PHASE_NONE);
	if (node < 0)
		return -EINVAL;
	str = xb_string(fit, node, "type");
	if (!str || strcmp(str, type))
		return -EINVAL;
	/* Only embedded data: data-offset/data-position could escape the bound. */
	if (fdt_getprop(fit, node, "data-offset", NULL) ||
	    fdt_getprop(fit, node, "data-position", NULL))
		return -EINVAL;
	*data = fdt_getprop(fit, node, "data", (int *)NULL);
	if (!*data || fit_image_get_data(fit, node, data, len) || !*len)
		return -EINVAL;
	fdt_for_each_subnode(hash, fit, node) {
		int vlen;
		const char *algo = xb_string(fit, hash, "algo");
		const char *hash_name = fdt_get_name(fit, hash, NULL);

		/* fit_image_verify() only visits children named with the hash prefix. */
		if (!hash_name || strncmp(hash_name, FIT_HASH_NODENAME,
					strlen(FIT_HASH_NODENAME)) ||
		    !algo || strcmp(algo, "sha256") ||
		    fdt_getprop(fit, hash, "ignore", NULL) ||
		    !fdt_getprop(fit, hash, "value", &vlen) || vlen != 32)
			return -EINVAL;
		hashes++;
	}
	if (hashes != 1 || !fit_image_verify(fit, node)) {
		printf("X-Boot: %s SHA-256 verification failed\n", key);
		return -EINVAL;
	}
	return node;
}

static int xb_entry(const void *fit, const char *name, struct xb_entry *entry)
{
	const char *str;
	int conf = fit_conf_get_node(fit, name);
	int kernel, ramdisk, dt;

	if (conf < 0) {
		printf("X-Boot: %s entry is unavailable\n", name);
		return -ENOENT;
	}
	memset(entry, 0, sizeof(*entry));
	str = xb_string(fit, conf, "xboot,os");
	if (!str || strcmp(str, name))
		return -EINVAL;
	entry->args = xb_string(fit, conf, "xboot,bootargs");
	if (!entry->args || strlen(entry->args) >= XB_ARGS / 2)
		return -EINVAL;
	entry->slot = xb_string(fit, conf, "xboot,slot");
	if (!strcmp(name, "android") && (!entry->slot ||
	    (strcmp(entry->slot, "a") && strcmp(entry->slot, "b"))))
		return -EINVAL;
	kernel = xb_part(fit, conf, "kernel", "kernel", &entry->kernel, &entry->kernel_len);
	ramdisk = xb_part(fit, conf, "ramdisk", "ramdisk", &entry->ramdisk, &entry->ramdisk_len);
	dt = xb_part(fit, conf, "fdt", "flat_dt", &entry->fdt, &entry->fdt_len);
	if (kernel < 0 || ramdisk < 0 || dt < 0)
		return -EINVAL;
	str = xb_string(fit, kernel, "arch");
	if (!str || strcmp(str, "arm64"))
		return -EINVAL;
	str = xb_string(fit, kernel, "os");
	if (!str || strcmp(str, "linux"))
		return -EINVAL;
	str = xb_string(fit, kernel, "compression");
	if (!str || (strcmp(str, "none") && strcmp(str, "gzip")))
		return -EINVAL;
	entry->gzip = !strcmp(str, "gzip");
	str = xb_string(fit, ramdisk, "compression");
	if (!str || strcmp(str, "none"))
		return -EINVAL;
	str = xb_string(fit, dt, "compression");
	if (!str || strcmp(str, "none") || entry->fdt_len > SZ_2M - XB_FDT_PAD ||
	    fdt_check_full(entry->fdt, entry->fdt_len))
		return -EINVAL;
	if (!IS_ENABLED(CONFIG_XBOOT_QEMU_TEST) &&
	    fdt_node_check_compatible(entry->fdt, 0, "oneplus,instantnoodle"))
		return -EINVAL;
	return 0;
}

/* Copy only ABL androidboot.* runtime values; never execute a command string. */
static int xb_args(const char *name, const struct xb_entry *entry, char *args)
{
	const char *runtime = NULL;
	int chosen = fdt_path_offset(gd->fdt_blob, "/chosen");
	const char *p;
	bool orange = false, slot = false;

	if (chosen >= 0)
		runtime = xb_string(gd->fdt_blob, chosen, "bootargs");
	strlcpy(args, entry->args, XB_ARGS);
	if (strcmp(name, "android"))
		return 0;
	for (p = runtime; p && *p;) {
		const char *end;
		size_t len;
		char expected[32];

		while (*p == ' ')
			p++;
		if (!*p)
			break;
		end = strchr(p, ' ');
		len = end ? end - p : strlen(p);
		if (len == strlen("androidboot.verifiedbootstate=orange") &&
		    !strncmp(p, "androidboot.verifiedbootstate=orange", len))
			orange = true;
		else if (len >= strlen("androidboot.verifiedbootstate=") &&
			 !strncmp(p, "androidboot.verifiedbootstate=", strlen("androidboot.verifiedbootstate=")))
			return -EPERM;
		snprintf(expected, sizeof(expected), "androidboot.slot_suffix=_%s", entry->slot);
		if (len == strlen(expected) && !strncmp(p, expected, len))
			slot = true;
		else if (len >= strlen("androidboot.slot_suffix=") &&
			 !strncmp(p, "androidboot.slot_suffix=", strlen("androidboot.slot_suffix="))) {
			puts("X-Boot: Android requires ABL orange state and matching source slot\n");
			return -EPERM;
		}
		if (((len > 12 && !strncmp(p, "androidboot.", 12)) ||
		     (len > 21 && !strncmp(p, "msm_drm.dsi_display0=", 21))) &&
		    strncmp(p, "androidboot.mode=", 17) &&
		    strncmp(p, "androidboot.slot_suffix=", 24) &&
		    strncmp(p, "androidboot.startupmode=", 24) &&
		    strncmp(p, "androidboot.dtb_idx=", 20) &&
		    strncmp(p, "androidboot.dtbo_idx=", 21) &&
		    strncmp(p, "androidboot.recoveryreason=", 27)) {
			if (!xb_arg_append(args, XB_ARGS, p, len))
				return -E2BIG;
		}
		p += len;
	}
	if (!orange || !slot) {
		puts("X-Boot: Android requires ABL orange state and matching source slot\n");
		return -EPERM;
	}
	{
		char suffix[128];

		snprintf(suffix, sizeof(suffix), "androidboot.mode=normal androidboot.slot_suffix=_%s androidboot.xboot=1",
			 entry->slot);
		if (!xb_arg_append(args, XB_ARGS, suffix, strlen(suffix)))
			return -E2BIG;
		snprintf(suffix, sizeof(suffix),
			 "androidboot.xboot_usb_phy_stage=%d androidboot.xboot_usb_phy_error=%d",
			 xboot_usb_phy_last_stage(), xboot_usb_phy_last_error());
		if (!xb_arg_append(args, XB_ARGS, suffix, strlen(suffix)))
			return -E2BIG;
		snprintf(suffix, sizeof(suffix), "androidboot.xboot_usb_start_error=%d",
			 xboot_usb_acm_last_start());
		if (!xb_arg_append(args, XB_ARGS, suffix, strlen(suffix)))
			return -E2BIG;
	}
	return 0;
}

static int xb_boot(const void *fit, const char *name)
{
	struct xb_entry entry;
	phys_addr_t kernel = SZ_4G, rd = SZ_4G, dt = SZ_4G;
	ulong rawlen, image_size, offset, load;
	char args[XB_ARGS], cmd[128];
	char *old_args;
	ulong old_daif;
	int ret;
	bool kr = false, rr = false, dr = false;
	bool quiet = xb_settings_quiet(), was_silent = gd->flags & GD_FLG_SILENT;

	if (xb_reset_pending) {
		puts("X-Boot: reset watchdog state uncertain; OS handoff refused\n");
		return CMD_RET_FAILURE;
	}
	if (!xb_storage_safe()) {
		puts("X-Boot: storage state uncertain; OS handoff refused\n");
		return CMD_RET_FAILURE;
	}
	if (quiet) gd->flags |= GD_FLG_SILENT;
	if (xb_entry(fit, name, &entry) || xb_args(name, &entry, args) ||
	    xb_settings_bootargs(args, sizeof(args))) {
		if (!was_silent) gd->flags &= ~GD_FLG_SILENT;
		puts("X-Boot: entry verification / boot arguments failed\n");
		return CMD_RET_FAILURE;
	}
	/* Respect the selected OS's static firmware carveouts before allocating. */
	boot_fdt_add_mem_rsv_regions((void *)entry.fdt);
	if (lmb_alloc_mem(LMB_MEM_ALLOC_MAX, SZ_2M, &kernel,
			  CONFIG_SYS_BOOTM_LEN + SZ_2M, LMB_NONE))
		goto fail;
	kr = true;
	/* Decompress at base+2M, then place at base+text_offset. */
	load = kernel + SZ_2M;
	rawlen = entry.kernel_len;
	if (entry.gzip) {
		if (!xb_gzip_header(entry.kernel, rawlen)) {
			puts("X-Boot: invalid or truncated gzip header\n");
			goto fail;
		}
		ret = gunzip((void *)load, CONFIG_SYS_BOOTM_LEN,
			     (void *)entry.kernel, &rawlen);
		if (ret)
			goto fail;
	} else {
		if (rawlen > CONFIG_SYS_BOOTM_LEN)
			goto fail;
		memcpy((void *)load, entry.kernel, rawlen);
	}
	if (rawlen < 64 || get_unaligned_le32((void *)(load + 56)) != 0x644d5241)
		goto fail;
	offset = get_unaligned_le64((void *)(load + 8));
	image_size = get_unaligned_le64((void *)(load + 16));
	if (!image_size || image_size > CONFIG_SYS_BOOTM_LEN || rawlen > image_size ||
	    offset > SZ_2M || (offset & (SZ_4K - 1)) ||
	    (get_unaligned_le64((void *)(load + 24)) & 1) ||
	    !(get_unaligned_le64((void *)(load + 24)) & BIT(3)))
		goto fail;
	memmove((void *)(kernel + offset), (void *)load, rawlen);
	load = kernel + offset;
	if (lmb_alloc_mem(LMB_MEM_ALLOC_MAX, SZ_4K, &rd, entry.ramdisk_len, LMB_NONE))
		goto fail;
	rr = true;
	if (lmb_alloc_mem(LMB_MEM_ALLOC_MAX, SZ_8K, &dt,
			  entry.fdt_len + XB_FDT_PAD, LMB_NONE))
		goto fail;
	dr = true;
	memcpy((void *)rd, entry.ramdisk, entry.ramdisk_len);
	if (fdt_open_into(entry.fdt, (void *)dt, entry.fdt_len + XB_FDT_PAD))
		goto fail;
	if (!strcmp(name, "android") && xb_copy_ddr_type((void *)dt, gd->fdt_blob))
		goto fail;
	old_args = env_get("bootargs") ? strdup(env_get("bootargs")) : NULL;
	if (env_get("bootargs") && !old_args)
		goto fail;
	if (xb_settings_record(name) || xb_state_bootargs(args, sizeof(args)) || env_set("bootargs", args)) {
		env_set("bootargs", old_args);
		free(old_args);
		goto fail;
	}
	/* booti handles cache/DMA cleanup, FDT memory fixups and ARM64 x0 handoff. */
	snprintf(cmd, sizeof(cmd), "booti %lx %llx:%zx %llx", load, rd,
		 entry.ramdisk_len, dt);
	printf("X-Boot: booting %s\n", name);
	ret = xb_usb_stop();
	if (ret) {
		env_set("bootargs", old_args);
		free(old_args);
		xb_usb_resume();
		printf("X-Boot: USB controller could not stop (%d); handoff refused\n", ret);
		goto fail;
	}
	/* booti can remain at the current EL, without an eret that masks DAIF. */
	puts("X-Boot USB stage 6: entering booti\n");
	asm volatile("mrs %0, daif\n\tmsr daifset, #0xf" : "=r" (old_daif) : : "memory");
	ret = run_command(cmd, 0);
	asm volatile("msr daif, %0" : : "r" (old_daif) : "memory");
	xb_usb_resume();
	env_set("bootargs", old_args);
	free(old_args);
	printf("X-Boot: %s handoff returned (%d)\n", name, ret);
fail:
	if (!was_silent) gd->flags &= ~GD_FLG_SILENT;
	if (dr)
		lmb_free(dt, entry.fdt_len + XB_FDT_PAD, LMB_NONE);
	if (rr)
		lmb_free(rd, entry.ramdisk_len, LMB_NONE);
	if (kr)
		lmb_free(kernel, CONFIG_SYS_BOOTM_LEN + SZ_2M, LMB_NONE);
	puts("X-Boot: boot failed; no partition or slot changes performed\n");
	return CMD_RET_FAILURE;
}

/* Selector FIT is the binding authority; never infer a partition from a name. */
static int xb_store_entry(const void *fallback, const char *name,
			  struct xb_storage_image *image)
{
	struct xb_entry baseline, entry;
	const char *uuid, *target, *label, *path;
	char args[XB_ARGS];
	int stores, node, configs, count = 0, child, ret, close_ret;

	memset(image, 0, sizeof(*image));
	stores = fdt_path_offset(fallback, "/xboot-stores");
	if (stores == -FDT_ERR_NOTFOUND)
		return -ENODATA;
	if (stores < 0)
		return -EINVAL;
	node = fdt_subnode_offset(fallback, stores, name);
	if (node == -FDT_ERR_NOTFOUND)
		return -ENODATA;
	if (node < 0)
		return -EINVAL;
	uuid = xb_string(fallback, node, "partuuid");
	label = xb_string(fallback, node, "partition-label");
	path = xb_string(fallback, node, "path");
	if (!uuid || xb_entry(fallback, name, &baseline))
		return -EINVAL;
	if ((fdt_getprop(fallback, node, "path", NULL) && !path) ||
	    (fdt_getprop(fallback, node, "partition-label", NULL) && !label))
		return -EINVAL;
	/* Establish the accepted platform carveouts before any storage DMA. */
	boot_fdt_add_mem_rsv_regions((void *)baseline.fdt);
	ret = xb_storage_load(uuid, name, label, path, image);
	close_ret = xb_storage_close();
	if (close_ret)
		return close_ret; /* retain buffers if DMA may still reference them */
	if (ret)
		return ret;
	target = xb_string(image->fit, 0, "xboot,target");
	if (!target || strcmp(target, IS_ENABLED(CONFIG_XBOOT_QEMU_TEST) ?
			      "qemu,virt" : "oneplus,instantnoodle"))
		return -EINVAL;
	configs = fdt_path_offset(image->fit, "/configurations");
	if (configs < 0)
		return -EINVAL;
	fdt_for_each_subnode(child, image->fit, configs)
		count++;
	if (count != 1 || xb_entry(image->fit, name, &entry) ||
	    (!strcmp(name, "android") && strcmp(entry.slot, baseline.slot)) ||
	    xb_args(name, &entry, args))
		return -EINVAL;
	printf("X-Boot: independent %s store verified; storage stopped\n", name);
	return 0;
}

static int xb_boot_selected(const void *fallback, const char *name, bool check)
{
	struct xb_storage_image image;
	int ret = xb_store_entry(fallback, name, &image);

	if (!xb_storage_safe()) {
		puts("X-Boot: storage state uncertain; OS handoff refused\n");
		return CMD_RET_FAILURE;
	}
	if (ret) {
		xb_storage_release(&image);
		if (check) {
			printf("X-Boot: independent %s store check failed (%d)\n", name, ret);
			return CMD_RET_FAILURE;
		}
		if (ret != -ENODATA)
			printf("X-Boot: independent %s store rejected (%d); using embedded fallback\n",
			       name, ret);
		return xb_boot(fallback, name);
	}
	ret = check ? CMD_RET_SUCCESS : xb_boot(image.fit, name);
	xb_storage_release(&image);
	/* A returned kernel handoff is a failure, not a reason to boot twice. */
	return ret;
}

static bool xb_menu_running, xb_menu_return;

/* The outer command owns the loop; result actions never recurse into bootmenu. */
static int xb_menu_loop(void)
{
	int delay = xb_settings_active() ? -1 : xb_settings_delay();
	int ret;

	if (xb_menu_running)
		return CMD_RET_FAILURE;
	xb_menu_running = true;
	do {
		xb_menu_return = false;
		if (xb_settings_prepare()) {
			ret = CMD_RET_FAILURE;
			break;
		}
		ret = run_commandf("bootmenu %d", delay);
		/* Esc / upstream Exit in settings returns to the main page. */
		if (xb_settings_active() && !xb_menu_return) {
			if (xb_settings_close()) { ret = CMD_RET_FAILURE; break; }
			xb_menu_return = true;
		}
		/* A user returning from a result page has already interrupted boot. */
		delay = -1;
	} while (xb_menu_return);
	if (xb_settings_close()) ret = CMD_RET_FAILURE;
	xb_menu_running = false;
	return ret;
}

/* Ignore arrow escape sequences; Enter/Power or a standalone Esc returns. */
static void xb_menu_wait_back(void)
{
	int ch;
	ulong start;

	for (;;) {
		schedule();
		if (!tstc()) {
			udelay(10000);
			continue;
		}
		ch = getchar();
		if (ch == '\r' || ch == '\n')
			break;
		if (ch != 0x1b)
			continue;
		start = get_timer(0);
		while (!tstc() && get_timer(start) < 50) {
			schedule();
			udelay(1000);
		}
		if (!tstc())
			break;
		ch = getchar();
		if (ch != '[' && ch != 'O')
			break;
		/* Arrow sequences end with a byte in 0x40..0x7e. */
		while (get_timer(start) < 50) {
			if (tstc()) {
				ch = getchar();
				if (ch >= 0x40 && ch <= 0x7e)
					break;
			} else {
				schedule();
				udelay(1000);
			}
		}
	}
	/* Consume the rest of CRLF/escape packets before the next selection page. */
	while (tstc())
		(void)getchar();
}

static int xb_check_entries(const void *fit, int states[2])
{
	struct xb_entry entry;
	const char *names[] = { "android", "linux" };
	int i, found = 0;

	for (i = 0; i < ARRAY_SIZE(names); i++) {
		if (fit_conf_get_node(fit, names[i]) < 0) {
			states[i] = 0;
			continue;
		}
		if (xb_entry(fit, names[i], &entry)) {
			states[i] = -1;
			printf("X-Boot: invalid %s entry\n", names[i]);
			return CMD_RET_FAILURE;
		}
		states[i] = 1;
		printf("X-Boot: %s ready (SHA-256 checked)\n", names[i]);
		found++;
	}
	return found ? CMD_RET_SUCCESS : CMD_RET_FAILURE;
}

static int xb_menu_report(const char *action)
{
	const void *fit;
	ulong size;
	int states[2] = { -2, -2 }, ret;
	const char *title, *line1, *line2;

	if (!xb_menu_running)
		return CMD_RET_USAGE;
	ret = xb_bundle(&fit, &size) ? CMD_RET_FAILURE : xb_check_entries(fit, states);
	title = !strcmp(action, "menu-check") ? "Boot verification" : "Available systems";
	line1 = states[0] == 1 ? "XeinOS - verified" : states[0] == -1 ?
		"XeinOS - verification failed" : states[0] == 0 ?
		"XeinOS - unavailable" : "XeinOS - not checked";
	line2 = states[1] == 1 ? "Arch Linux - verified" : states[1] == -1 ?
		"Arch Linux - verification failed" : states[1] == 0 ?
		"Arch Linux - unavailable" : "Arch Linux - not checked";
	if (!xb_menu_result(title, line1, line2, ret == CMD_RET_SUCCESS))
		printf("\n%s\n%s\n%s\n", title, line1, line2);
	puts("X-Boot: Press Power / Enter or Esc to return to the menu\n");
	xb_menu_wait_back();
	xb_menu_result_end();
	xb_menu_return = true;
	return CMD_RET_SUCCESS;
}

/*
 * Vendor boot-mode request via PM8150 GEN2 PON. Reason encodings match the
 * working OP8 msm-poweroff / qpnp-power-on source. No BCB or slot writes.
 * The APSS watchdog reset and ABL routing still need hardware validation.
 */
#define XB_PON_BASE		0x0800
#define XB_PON_SOFT_RB_SPARE	0x8f
#define XB_PON_REASON_SHIFT	1
#define XB_PON_REASON_MASK	0xfe
#define XB_PON_MODE_BOOTLOADER	0x2
#define XB_PON_MODE_RECOVERY	0x1

#if CONFIG_IS_ENABLED(DM_PMIC)

static struct udevice *xb_pon_pmic(void)
{
	ofnode node = ofnode_path("/soc@0/spmi@c440000/pmic@0");
	struct udevice *pmic;
	int ret;

	ret = uclass_find_device_by_ofnode(UCLASS_PMIC, node, &pmic);
	if (ret) {
		printf("X-Boot: PMIC not found (%d)\n", ret);
		return NULL;
	}
	if (!device_active(pmic)) {
		ret = device_probe(pmic);
		if (ret) {
			printf("X-Boot: PMIC probe failed (%d)\n", ret);
			return NULL;
		}
	}
	return pmic;
}

/* Write the PON soft-reboot spare bits, then read back to confirm it stuck. */
static int xb_pon_spare(unsigned int bits, unsigned int *previous)
{
	struct udevice *pmic = xb_pon_pmic();
	int val, ret, back;

	if (!pmic)
		return -1;
	val = pmic_reg_read(pmic, XB_PON_BASE + XB_PON_SOFT_RB_SPARE);
	if (val < 0) {
		printf("X-Boot: PON read failed (%d)\n", val);
		return -1;
	}
	if (previous) *previous = val & XB_PON_REASON_MASK;
	val = (val & ~XB_PON_REASON_MASK) | ((int)bits & XB_PON_REASON_MASK);
	ret = pmic_reg_write(pmic, XB_PON_BASE + XB_PON_SOFT_RB_SPARE, val);
	if (ret) {
		printf("X-Boot: PON write failed (%d)\n", ret);
		return -1;
	}
	back = pmic_reg_read(pmic, XB_PON_BASE + XB_PON_SOFT_RB_SPARE);
	printf("X-Boot: PON spare write 0x%x read-back %d\n", val & 0xff, back);
	if (back < 0 || (back & XB_PON_REASON_MASK) != (val & XB_PON_REASON_MASK)) {
		puts("X-Boot: PON read-back failed; reset refused\n");
		return -EIO;
	}
	return 0;
}

static void xb_pon_dump(void)
{
	static const unsigned regs[] = { 0x04, 0x05, 0x08, XB_PON_SOFT_RB_SPARE };
	struct udevice *pmic = xb_pon_pmic();
	unsigned i;

	if (!pmic) {
		puts("X-Boot probe: PON PMIC unavailable\n");
		return;
	}
	printf("X-Boot probe: PON regs");
	for (i = 0; i < ARRAY_SIZE(regs); i++)
		printf(" %02x=%d", regs[i], pmic_reg_read(pmic, XB_PON_BASE + regs[i]));
	puts("\n");
}
#else
static int xb_pon_spare(unsigned int bits, unsigned int *previous)
{
	(void)bits;
	(void)previous;
	return -1;
}

static void xb_pon_dump(void)
{
	puts("X-Boot probe: PON unavailable (no DM_PMIC)\n");
}
#endif

static struct udevice *xb_sysreset_by_name(const char *name)
{
	struct udevice *dev;

	for (uclass_first_device(UCLASS_SYSRESET, &dev); dev;
	     uclass_next_device(&dev))
		if (dev->driver && !strcmp(dev->driver->name, name))
			return dev;
	return NULL;
}

/*
 * Reset the SoC. U-Boot's sysreset walk stops at the first -EINPROGRESS, which
 * the PSCI handler returns whether or not the SMC actually reset the device.
 * As an ABL payload the PSCI SYSTEM_RESET can return without resetting, so call
 * PSCI explicitly (it keeps the PMIC state on success and does not return), then
 * force the qcom PSHOLD hardware reset (writes PS_HOLD=0) since that always
 * resets. Falls back to the generic do_reset.
 */
static void xb_reset_hardware(void)
{
	struct udevice *dev = xb_sysreset_by_name("psci-sysreset");

	/* Warm reset preserves the PMIC PON soft-reboot reason. */
	if (dev)
		sysreset_request(dev, SYSRESET_COLD);	/* no-op if it returns */
	dev = xb_sysreset_by_name("qcom_pshold");
	if (dev)
		sysreset_request(dev, SYSRESET_COLD);	/* real hardware reset */
	do_reset(NULL, 0, 0, NULL);
}

static int xb_reboot(void)
{
	puts("X-Boot: rebooting\n");
	udelay(20000);
	xb_reset_hardware();
	puts("X-Boot: reset returned; reboot not supported on this target\n");
	return CMD_RET_FAILURE;
}

/* Drive the Qualcomm PS_HOLD line low from the control tree address, which
 * removes all PMIC rails (the same thing the Linux msm-poweroff driver does). */
static int xb_pshold_off(void)
{
	ofnode n = ofnode_by_compatible(ofnode_null(), "qcom,pshold");
	fdt_addr_t addr;

	if (!ofnode_valid(n))
		return -1;
	addr = ofnode_get_addr(n);
	if (addr == FDT_ADDR_T_NONE)
		return -1;
	writel(0, map_physmem(addr, 4, MAP_NOCACHE));
	mdelay(10000);
	return 0;
}

static int xb_shutdown(void)
{
	puts("X-Boot: powering off\n");
	udelay(20000);
#if CONFIG_IS_ENABLED(SYSRESET)
	sysreset_walk(SYSRESET_POWER_OFF);	/* PSCI SYSTEM_OFF if available */
#endif
	if (xb_pshold_off())
		puts("X-Boot: PS_HOLD register unavailable\n");
	printf("X-Boot: power off not supported on this target\n");
	return CMD_RET_FAILURE;
}

/*
 * Do not use wdt_expire_now(): its generic fallback hangs forever if the
 * hardware does not reset. Wait without scheduling/feed callbacks, then
 * positively stop the watchdog before rolling back PON and restoring USB.
 * Do not fall back to a cold PS_HOLD reset for vendor-mode requests.
 */
static struct udevice *xb_reboot_watchdog(void)
{
	struct udevice *dev;

	for (uclass_first_device(UCLASS_WDT, &dev); dev;
	     uclass_next_device(&dev))
		if (dev->driver && !strcmp(dev->driver->name, "qcom_wdt"))
			return dev;
	return NULL;
}

static int xb_vendor_reboot(const char *mode, unsigned int reason)
{
	struct udevice *dev = xb_reboot_watchdog();
	unsigned int previous = ~0U;
	int ret, stop_ret;

	if (!dev) {
		puts("X-Boot: vendor-mode reset unavailable (no QCOM watchdog)\n");
		return CMD_RET_FAILURE;
	}
	ret = xb_usb_stop();
	if (ret) {
		xb_usb_resume();
		printf("X-Boot: USB stop failed (%d); reset refused\n", ret);
		return CMD_RET_FAILURE;
	}
	ret = xb_pon_spare(reason << XB_PON_REASON_SHIFT, &previous);
	if (ret) {
		/* A mismatch may follow a completed write; restore the previous reason. */
		if (previous != ~0U && xb_pon_spare(previous, NULL))
			puts("X-Boot: PON rollback failed; inspect PON before a later reboot\n");
		xb_usb_resume();
		return CMD_RET_FAILURE;
	}
	printf("X-Boot: requesting vendor %s; bounded APSS watchdog reset\n", mode);
	udelay(20000);
	ret = wdt_start(dev, 128, 0);
	if (!ret)
		/* udelay()/mdelay() schedule cyclic watchdog feeding; avoid them. */
		__udelay(200000);
	/* A real reset never reaches here. Even start errors may be partial. */
	stop_ret = wdt_stop(dev);
	if (stop_ret) {
		xb_reset_pending = true;
		printf("X-Boot: watchdog stop failed (%d); keep reset reason, require hardware reset\n",
		       stop_ret);
		return CMD_RET_FAILURE;
	}
	if (xb_pon_spare(previous, NULL))
		puts("X-Boot: PON rollback failed; inspect PON before a later reboot\n");
	xb_usb_resume();
	printf("X-Boot: %s reset did not occur (start=%d); request failed\n", mode, ret);
	return CMD_RET_FAILURE;
}

/* Read-only capability/state survey for fastboot, A/B, reset and display work. */
static void xb_probe(void)
{
	static const char *const compat[] = {
		"qcom,pshold", "qcom,kpss-wdt", "qcom,gcc-sm8250",
		"qcom,pm8998-pon", "qcom,sm8250-qmp-ufs-phy",
	};
	int chosen = fdt_path_offset(gd->fdt_blob, "/chosen");
	const char *args = chosen >= 0 ? xb_string(gd->fdt_blob, chosen, "bootargs") : NULL;
	ulong start = xb_cell(gd->fdt_blob, chosen, "linux,initrd-start");
	ulong end = xb_cell(gd->fdt_blob, chosen, "linux,initrd-end");
	struct udevice *dev;
	struct video_priv *vp;
	int i;

	printf("X-Boot probe: chosen=%s\n", chosen >= 0 ? "present" : "absent");
	printf("X-Boot probe: bootargs=%s\n", args ? args : "absent");
	printf("X-Boot probe: initrd=%lx-%lx size=%lu\n",
	       start, end, end > start ? end - start : 0);
	printf("X-Boot probe: DRAM");
	for (i = 0; i < CONFIG_NR_DRAM_BANKS; i++) {
		if (!gd->bd->bi_dram[i].size)
			continue;
		printf(" %llx+%llx",
		       (unsigned long long)gd->bd->bi_dram[i].start,
		       (unsigned long long)gd->bd->bi_dram[i].size);
	}
	puts("\n");
	printf("X-Boot probe: sysreset");
	for (uclass_find_first_device(UCLASS_SYSRESET, &dev); dev;
	     uclass_find_next_device(&dev))
		printf(" %s", dev->driver ? dev->driver->name : "?");
	puts("\n");
	printf("X-Boot probe: wdt");
	for (uclass_find_first_device(UCLASS_WDT, &dev); dev;
	     uclass_find_next_device(&dev))
		printf(" %s", dev->driver ? dev->driver->name : "?");
	puts("\n");
	printf("X-Boot probe: nodes");
	for (i = 0; i < ARRAY_SIZE(compat); i++)
		printf(" %s=%c", compat[i],
		       ofnode_valid(ofnode_by_compatible(ofnode_null(), compat[i])) ? 'y' : 'n');
	puts("\n");
	if (!uclass_find_first_device(UCLASS_VIDEO, &dev) && dev) {
		vp = dev_get_uclass_priv(dev);
		printf("X-Boot probe: video driver=%s active=%d fb=%p size=%d %dx%d bpp=%d stride=%d fmt=%d\n",
		       dev->driver ? dev->driver->name : "?", device_active(dev),
		       vp ? vp->fb : NULL, vp ? vp->fb_size : 0, vp ? vp->xsize : 0,
		       vp ? vp->ysize : 0, vp ? vp->bpix : 0, vp ? vp->line_length : 0,
		       vp ? vp->format : 0);
	} else {
		puts("X-Boot probe: video unavailable\n");
	}
	xb_pon_dump();
}

#include "xboot_firmware.h"

static int xb_prepare_state(const void *fit)
{
	struct xb_entry android, linux_entry;
	int ret;

	if (!xb_state_bound(fit)) return 0;
	/* Reserve both accepted platform maps before the first settings DMA. */
	if (xb_entry(fit, "android", &android) || xb_entry(fit, "linux", &linux_entry)) {
		puts("X-Boot settings: invalid memory contract; using session defaults\n");
		return 0;
	}
	boot_fdt_add_mem_rsv_regions((void *)android.fdt);
	boot_fdt_add_mem_rsv_regions((void *)linux_entry.fdt);
	ret = xb_state_load(fit);
	if (ret) printf("X-Boot settings: load failed (%d); session settings retained\n", ret);
	return xb_state_safe() ? 0 : CMD_RET_FAILURE;
}

static int do_xboot(struct cmd_tbl *cmdtp, int flag, int argc, char *const argv[])
{
	const void *fit;
	ulong size;
	int states[2] = { 0, 0 };

#if CONFIG_IS_ENABLED(XBOOT_FIRMWARE) && CONFIG_IS_ENABLED(SPMI)
	if (argc == 2 && !strcmp(argv[1], "typec-status"))
		return xb_typec_status();
#endif

#if CONFIG_IS_ENABLED(XBOOT_FIRMWARE)
	if (argc == 2 && (!strcmp(argv[1], "firmware") || !strcmp(argv[1], "firmware-check"))) {
		if (xb_bundle(&fit, &size)) return CMD_RET_FAILURE;
		return xb_firmware(fit, !strcmp(argv[1], "firmware-check"));
	}
#endif

	if (argc == 2 && (!strcmp(argv[1], "menu") || !strcmp(argv[1], "settings") ||
			 !strcmp(argv[1], "state") || !strcmp(argv[1], "state-save"))) {
		if (xb_bundle(&fit, &size) || xb_prepare_state(fit)) return CMD_RET_FAILURE;
	}
	if (argc == 2 && !strcmp(argv[1], "state")) {
		xb_state_report(); return CMD_RET_SUCCESS;
	}
	if (argc == 2 && !strcmp(argv[1], "state-save"))
		return xb_state_save() ? CMD_RET_FAILURE : CMD_RET_SUCCESS;
	if (argc == 2 && !strcmp(argv[1], "menu"))
		return xb_menu_loop();
	if (argc == 2 && !strcmp(argv[1], "settings")) {
		if (xb_settings_open()) return CMD_RET_FAILURE;
		if (!xb_menu_running) return xb_menu_loop();
		xb_menu_return = true;
		return CMD_RET_SUCCESS;
	}
	if (argc == 3 && !strcmp(argv[1], "setting")) {
		int ret = xb_settings_action(argv[2]);
		if (!ret && strcmp(argv[2], "info") && strcmp(argv[2], "back")) ret = xb_state_save();
		xb_menu_return = xb_settings_active() || !strcmp(argv[2], "back");
		return ret ? CMD_RET_FAILURE : CMD_RET_SUCCESS;
	}
	if (argc == 2 && (!strcmp(argv[1], "menu-check") || !strcmp(argv[1], "menu-list")))
		return xb_menu_report(argv[1]);
	if (argc == 2 && !strcmp(argv[1], "menu-console")) {
		xb_menu_return = false;
		env_set("bootretry", "-1");
		puts("X-Boot: Console. Use 'run menucmd' to return to the selection page.\n");
		return CMD_RET_SUCCESS;
	}
	if (argc == 2 && !strcmp(argv[1], "fastboot"))
		return xb_vendor_reboot("fastboot", XB_PON_MODE_BOOTLOADER);
	if (argc == 2 && !strcmp(argv[1], "recovery"))
		return xb_vendor_reboot("recovery", XB_PON_MODE_RECOVERY);
	if (argc == 2 && !strcmp(argv[1], "reboot"))
		return xb_reboot();
	if (argc == 2 && !strcmp(argv[1], "shutdown"))
		return xb_shutdown();
	if (argc == 2 && !strcmp(argv[1], "keys"))
		return xb_keys_dump();
	if (argc == 2 && !strcmp(argv[1], "probe")) {
		xb_probe();
		return CMD_RET_SUCCESS;
	}
	if (argc == 2 && !strcmp(argv[1], "usb-state")) {
		printf("X-Boot USB: ACM initialization status=%d\n",
		       xboot_usb_acm_last_start());
		printf("X-Boot USB: PHY stage=%d initialization status=%d\n",
		       xboot_usb_phy_last_stage(), xboot_usb_phy_last_error());
		return xboot_usb_qscratch_state(false);
	}
	if (argc == 2 && !strcmp(argv[1], "usb-stop"))
		return xb_usb_stop() ? CMD_RET_FAILURE : CMD_RET_SUCCESS;
	if (argc == 2 && !strcmp(argv[1], "usb-resume")) {
		xboot_usb_acm_retry();
		xb_usb_resume();
		return CMD_RET_SUCCESS;
	}
	if (argc == 2 && !strcmp(argv[1], "discover")) {
		int chosen = fdt_path_offset(gd->fdt_blob, "/chosen");
		ulong start = xb_cell(gd->fdt_blob, chosen, "linux,initrd-start");
		ulong end = xb_cell(gd->fdt_blob, chosen, "linux,initrd-end");

		env_set("xboot_addr", NULL);
		env_set("xboot_size", NULL);
		if (chosen < 0 || end <= start || end - start > XB_MAX_BUNDLE ||
		    !xb_ram(start, end - start))
			return CMD_RET_FAILURE;
		env_set_hex("xboot_addr", start);
		env_set_hex("xboot_size", end - start);
		if (xb_bundle(&fit, &size))
			return CMD_RET_FAILURE;
		puts("X-Boot: discovered ABL boot bundle\n");
		return CMD_RET_SUCCESS;
	}
	if (!((argc == 2 && (!strcmp(argv[1], "check") || !strcmp(argv[1], "list"))) ||
	      (argc == 3 && (!strcmp(argv[1], "boot") || !strcmp(argv[1], "boot-embedded") ||
			     !strcmp(argv[1], "store-check")) &&
	       (!strcmp(argv[2], "linux") || !strcmp(argv[2], "android")))))
		return CMD_RET_USAGE;
	if (xb_bundle(&fit, &size))
		return CMD_RET_FAILURE;
	if (!strcmp(argv[1], "boot") &&
	    xb_prepare_state(fit)) return CMD_RET_FAILURE;
	if (!strcmp(argv[1], "boot"))
		return xb_boot_selected(fit, argv[2], false);
	if (!strcmp(argv[1], "boot-embedded")) {
		int ret;
		xb_state_inhibit(true);
		ret = xb_boot(fit, argv[2]);
		xb_state_inhibit(false);
		return ret;
	}
	if (!strcmp(argv[1], "store-check"))
		return xb_boot_selected(fit, argv[2], true);
	return xb_check_entries(fit, states);
}

U_BOOT_CMD(xboot, 3, 0, do_xboot, "X-Boot Linux / Android boot manager",
	   "discover - find FIT in the ABL-provided initrd\n"
	   "xboot menu - selection page; result pages return without nesting\n"
	   "xboot fastboot | recovery - PON request + watchdog reset to vendor mode\n"
	   "xboot settings - default/delay/quiet/remember/graphics\n"
	   "xboot state | state-save - inspect or save explicitly bound private settings\n"
	   "xboot reboot | shutdown - reset or power off the device\n"
	   "xboot keys | usb-state - read-only hardware diagnostics\n"
	   "xboot probe - read-only capability/state survey (chosen/reset/video/PON)\n"
	   "xboot usb-stop | usb-resume - debug USB ownership without booting\n"
	   "xboot list | check - validate bounded boot bundle\n"
	   "xboot store-check linux | android - read and verify a bound independent store\n"
	   "xboot boot-embedded linux | android - use embedded rescue without reading stores\n"
	   "xboot boot linux | android - verify and hand off to an ARM64 kernel");
