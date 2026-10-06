// SPDX-License-Identifier: GPL-2.0-or-later
/* X-Boot: a read-only, second-stage Linux/Android boot manager. */
#include <blk.h>
#include <bootm.h>
#include <command.h>
#include <cyclic.h>
#include <env.h>
#include <part.h>
#include <scsi.h>
#include <ufs.h>
#include <fdt_support.h>
#include <gzip.h>
#include <image.h>
#include <lmb.h>
#include <malloc.h>
#include <mapmem.h>
#include <stdio_dev.h>
#include <sysreset.h>
#include <time.h>
#include <dm.h>
#include <dm/device-internal.h>
#include <dm/uclass.h>
#include <dm/uclass-internal.h>
#include <dm/ofnode.h>
#include <power/pmic.h>
#include <asm/global_data.h>
#include <asm/io.h>
#include <asm/unaligned.h>
#include <linux/sizes.h>
#include <linux/delay.h>
#include "xboot_bounds.h"
#include "xboot_ddr.h"
#include "xboot_keys.h"
#include "xboot_menu.h"
#include "xboot_usb_state.h"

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

	if (xb_entry(fit, name, &entry) || xb_args(name, &entry, args))
		return CMD_RET_FAILURE;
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
	if (env_set("bootargs", args)) {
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
	if (dr)
		lmb_free(dt, entry.fdt_len + XB_FDT_PAD, LMB_NONE);
	if (rr)
		lmb_free(rd, entry.ramdisk_len, LMB_NONE);
	if (kr)
		lmb_free(kernel, CONFIG_SYS_BOOTM_LEN + SZ_2M, LMB_NONE);
	puts("X-Boot: boot failed; no partition or slot changes performed\n");
	return CMD_RET_FAILURE;
}

static bool xb_menu_running, xb_menu_return;

/* The outer command owns the loop; result actions never recurse into bootmenu. */
static int xb_menu_loop(void)
{
	const char *value = env_get("xboot_menu_delay");
	int delay = value ? simple_strtol(value, NULL, 10) : 15;
	int ret;

	if (xb_menu_running)
		return CMD_RET_FAILURE;
	if (delay < -1 || delay > 3600)
		delay = 15;
	xb_menu_running = true;
	do {
		xb_menu_return = false;
		ret = run_commandf("bootmenu %d", delay);
		/* A user returning from a result page has already interrupted boot. */
		delay = -1;
	} while (xb_menu_return);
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
 * Return to the vendor bootloader's fastboot by setting the PMIC PON reboot-mode
 * spare bits and warm-resetting, exactly like Linux "reboot bootloader" does.
 * This is a single PMIC register write over SPMI: no partition, A/B metadata or
 * persistent store is modified. Values come from the mainline OP8 tree
 * (qcom,pm8998-pon, GEN2 reason shift 1; mode-bootloader = 0x2).
 */
#if CONFIG_IS_ENABLED(DM_PMIC)
#define XB_PON_BASE		0x0800
#define XB_PON_SOFT_RB_SPARE	0x8f
#define XB_PON_REASON_SHIFT	1
#define XB_PON_REASON_MASK	0xfe
#define XB_PON_MODE_BOOTLOADER	0x2

/* Write the PON soft-reboot spare bits (already shifted, 0 clears them). */
static int xb_pon_spare(unsigned int bits)
{
	ofnode node = ofnode_path("/soc@0/spmi@c440000/pmic@0");
	struct udevice *pmic;
	int val, ret;

	ret = uclass_find_device_by_ofnode(UCLASS_PMIC, node, &pmic);
	if (ret) {
		printf("X-Boot: PMIC not found (%d)\n", ret);
		return -1;
	}
	if (!device_active(pmic)) {
		ret = device_probe(pmic);
		if (ret) {
			printf("X-Boot: PMIC probe failed (%d)\n", ret);
			return -1;
		}
	}
	val = pmic_reg_read(pmic, XB_PON_BASE + XB_PON_SOFT_RB_SPARE);
	if (val < 0) {
		printf("X-Boot: PON read failed (%d)\n", val);
		return -1;
	}
	val = (val & ~XB_PON_REASON_MASK) | ((int)bits & XB_PON_REASON_MASK);
	ret = pmic_reg_write(pmic, XB_PON_BASE + XB_PON_SOFT_RB_SPARE, val);
	if (ret) {
		printf("X-Boot: PON write failed (%d)\n", ret);
		return -1;
	}
	return 0;
}
#else
static int xb_pon_spare(unsigned int bits)
{
	(void)bits;
	return -1;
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

#if CONFIG_IS_ENABLED(UFS) && CONFIG_IS_ENABLED(SCSI) && CONFIG_IS_ENABLED(BLK)
/*
 * Set the Android bootloader command (BCB) in the misc partition, exactly what
 * Android's "reboot bootloader" does (command = "bootonce-bootloader"). Unlike
 * the PON soft-reboot spare this survives any reset type, so the vendor ABL
 * reliably re-enters fastboot. Writes only the first misc block.
 */
static int xb_misc_set_bcb(const char *command)
{
	struct blk_desc *desc;
	struct disk_partition info;
	char *buf;
	int ret;

	/* UFS is exposed as a SCSI block device; bring it up. */
	ufs_probe();
	scsi_scan(false);

	ret = blk_get_device_part_str("scsi", "0", &desc, &info, 1);
	if (ret < 0 || !desc) {
		printf("X-Boot: no scsi block device (%d)\n", ret);
		return -1;
	}
	if (part_get_info_by_name(desc, "misc", &info) < 0) {
		puts("X-Boot: misc partition not found\n");
		return -1;
	}
	buf = malloc(desc->blksz);
	if (!buf)
		return -1;
	if (blk_dread(desc, info.start, 1, buf) != 1) {
		puts("X-Boot: misc read failed\n");
		free(buf);
		return -1;
	}
	memset(buf, 0, 32);
	snprintf(buf, 32, "%s", command);
	if (blk_dwrite(desc, info.start, 1, buf) != 1) {
		puts("X-Boot: misc write failed\n");
		free(buf);
		return -1;
	}
	free(buf);
	return 0;
}
#else
static int xb_misc_set_bcb(const char *command)
{
	(void)command;
	return -1;
}
#endif

static int xb_fastboot_reboot(void)
{
	if (xb_misc_set_bcb("bootonce-bootloader")) {
		/* Fall back to the mainline PON soft-reboot spare. */
		puts("X-Boot: BCB write failed; trying PON reboot mode\n");
		if (xb_pon_spare(XB_PON_MODE_BOOTLOADER << XB_PON_REASON_SHIFT)) {
			puts("X-Boot: cannot request fastboot\n");
			return CMD_RET_FAILURE;
		}
	}
	puts("X-Boot: requesting vendor fastboot; resetting\n");
	/* Let the console flush, then reset. */
	udelay(20000);
	xb_reset_hardware();
	return CMD_RET_SUCCESS;	/* not reached */
}

static int do_xboot(struct cmd_tbl *cmdtp, int flag, int argc, char *const argv[])
{
	const void *fit;
	ulong size;
	int states[2] = { 0, 0 };

	if (argc == 2 && !strcmp(argv[1], "menu"))
		return xb_menu_loop();
	if (argc == 2 && (!strcmp(argv[1], "menu-check") || !strcmp(argv[1], "menu-list")))
		return xb_menu_report(argv[1]);
	if (argc == 2 && !strcmp(argv[1], "menu-console")) {
		xb_menu_return = false;
		env_set("bootretry", "-1");
		puts("X-Boot: Console. Use 'run menucmd' to return to the selection page.\n");
		return CMD_RET_SUCCESS;
	}
	if (argc == 2 && !strcmp(argv[1], "fastboot"))
		return xb_fastboot_reboot();
	if (argc == 2 && !strcmp(argv[1], "reboot"))
		return xb_reboot();
	if (argc == 2 && !strcmp(argv[1], "shutdown"))
		return xb_shutdown();
	if (argc == 2 && !strcmp(argv[1], "keys"))
		return xb_keys_dump();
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
	if (argc < 2 || argc > 3)
		return CMD_RET_USAGE;
	if (strcmp(argv[1], "check") && strcmp(argv[1], "list") && strcmp(argv[1], "boot"))
		return CMD_RET_USAGE;
	if ((!strcmp(argv[1], "boot") && (argc != 3 ||
	    (strcmp(argv[2], "linux") && strcmp(argv[2], "android")))) ||
	    (strcmp(argv[1], "boot") && argc != 2))
		return CMD_RET_USAGE;
	if (xb_bundle(&fit, &size))
		return CMD_RET_FAILURE;
	if (!strcmp(argv[1], "boot"))
		return xb_boot(fit, argv[2]);
	return xb_check_entries(fit, states);
}

U_BOOT_CMD(xboot, 3, 0, do_xboot, "X-Boot Linux / Android boot manager",
	   "discover - find FIT in the ABL-provided initrd\n"
	   "xboot menu - selection page; result pages return without nesting\n"
	   "xboot fastboot - set PMIC reboot mode and reset to the vendor fastboot\n"
	   "xboot reboot | shutdown - reset or power off the device\n"
	   "xboot keys | usb-state - read-only hardware diagnostics\n"
	   "xboot usb-stop | usb-resume - debug USB ownership without booting\n"
	   "xboot list | check - validate bounded boot bundle\n"
	   "xboot boot linux | android - verify and hand off to an ARM64 kernel");
