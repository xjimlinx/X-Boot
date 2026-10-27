/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef XBOOT_RUNTIME_H
#define XBOOT_RUNTIME_H

#ifdef XBOOT_RUNTIME_HOST
#include <stdint.h>
#include <string.h>
#include <libfdt.h>
#else
#include <linux/libfdt.h>
#include <linux/string.h>
#endif
#include <stdio.h>
#include "xboot_ddr.h"

/* No malloc and no fixed RAM map: called before driver-model relocation. */
static unsigned long long xb_rt_number(const void *p, int len)
{
	const unsigned char *bytes = p;
	unsigned long long value = 0;
	int i;

	if (len != 4 && len != 8)
		return 0;
	for (i = 0; i < len; i++)
		value = (value << 8) | bytes[i];
	return value;
}

static int xb_rt_cells(const void *fdt, int node)
{
	int len;
	const fdt32_t *p = fdt_getprop(fdt, node, "#address-cells", &len);

	if (!p || len != 4 || xb_rt_number(p, 4) != 2)
		return -FDT_ERR_BADVALUE;
	p = fdt_getprop(fdt, node, "#size-cells", &len);
	return p && len == 4 && xb_rt_number(p, 4) == 2 ? 0 : -FDT_ERR_BADVALUE;
}

static int xb_runtime_merge(void *control, const void *firmware)
{
	const fdt64_t *banks, *reg;
	const void *p;
	const char *path;
	unsigned long long start, end, base, size, pixels;
	int memory, chosen, reserved, symbols, node, dst, len, bank_len, prop, ret, i, valid = 0;
	int width, height, stride;
	char name[40];

	if (control == firmware || fdt_check_header(control) || fdt_check_header(firmware) ||
	    fdt_totalsize(control) > 1024 * 1024 || fdt_totalsize(firmware) > 4 * 1024 * 1024 ||
	    fdt_check_full(control, fdt_totalsize(control)) ||
	    fdt_check_full(firmware, fdt_totalsize(firmware)) ||
	    xb_rt_cells(control, 0) || xb_rt_cells(firmware, 0))
		return -FDT_ERR_BADVALUE;
	memory = fdt_path_offset(firmware, "/memory");
	banks = fdt_getprop(firmware, memory, "reg", &bank_len);
	if (!banks || bank_len < 16 || bank_len > 24 * 16 || bank_len % 16)
		return -FDT_ERR_BADVALUE;
	for (i = 0; i < bank_len / 8; i += 2) {
		base = xb_rt_number(&banks[i], 8);
		size = xb_rt_number(&banks[i + 1], 8);
		if (base > ~0ULL - size)
			return -FDT_ERR_BADVALUE;
		valid += !!size;
	}
	if (!valid)
		return -FDT_ERR_BADVALUE;
	chosen = fdt_path_offset(firmware, "/chosen");
	p = fdt_getprop(firmware, chosen, "linux,initrd-start", &len);
	start = p ? xb_rt_number(p, len) : 0;
	p = fdt_getprop(firmware, chosen, "linux,initrd-end", &len);
	end = p ? xb_rt_number(p, len) : 0;
	if (!start || end <= start || end - start > 96ULL * 1024 * 1024)
		return -FDT_ERR_BADVALUE;
	for (i = 0; i < bank_len / 8; i += 2) {
		base = xb_rt_number(&banks[i], 8);
		size = xb_rt_number(&banks[i + 1], 8);
		if (start >= base && end <= base + size)
			break;
	}
	if (i == bank_len / 8)
		return -FDT_ERR_BADVALUE;
	dst = fdt_path_offset(control, "/memory");
	ret = fdt_setprop(control, dst, "reg", banks, bank_len);
	if (ret)
		return ret;

	/* Preserve runtime/security metadata, keeping the internal console path. */
	ret = xb_copy_ddr_type(control, firmware);
	if (ret)
		return ret;
	fdt_for_each_property_offset(prop, firmware, chosen) {
		p = fdt_getprop_by_offset(firmware, prop, &path, &len);
		if (!p || len > 16384)
			return -FDT_ERR_BADVALUE;
		if (!strcmp(path, "stdout-path") || !strcmp(path, "linux,stdout-path"))
			continue;
		dst = fdt_path_offset(control, "/chosen");
		ret = fdt_setprop(control, dst, path, p, len);
		if (ret)
			return ret;
	}
	if (prop != -FDT_ERR_NOTFOUND)
		return prop;

	reserved = fdt_path_offset(firmware, "/reserved-memory");
	if (reserved < 0 || xb_rt_cells(firmware, reserved))
		return -FDT_ERR_BADVALUE;
	/* Reserve all static firmware ranges without binding downstream drivers. */
	i = 0;
	fdt_for_each_subnode(node, firmware, reserved) {
		reg = fdt_getprop(firmware, node, "reg", &len);
		if (!reg)
			continue;
		if (len < 16 || len % 16 || len > 4096)
			return -FDT_ERR_BADVALUE;
		/* Upstream reserves only the first reg tuple of each child. Split
		 * tuples so every firmware carveout reaches its allocator. */
		for (int j = 0; j < len / 8; j += 2) {
			base = xb_rt_number(&reg[j], 8);
			size = xb_rt_number(&reg[j + 1], 8);
			if (base > ~0ULL - size || ++i > 128)
				return -FDT_ERR_BADVALUE;
			if (!size)
				continue;
			/* A firmware trial already excludes its whole working window.
			 * Do not add an overlapping ABL subrange: this pinned LMB rejects
			 * overlapping nonzero flags, even when both are NOMAP. Ordinary
			 * control trees have no such owner and keep the existing import.
			 */
			{
				int owner = fdt_path_offset(control, "/reserved-memory/xboot-uefi-working@9f800000"), bytes;
				const void *owned = fdt_getprop(control, owner, "reg", &bytes);
				if (owned && bytes == 16 && xb_rt_number(owned, 8) == 0x9f800000ULL &&
				    xb_rt_number((const unsigned char *)owned + 8, 8) == 0x800000ULL &&
				    fdt_getprop(control, owner, "no-map", NULL) &&
				    base >= 0x9f800000ULL && base < 0xa0000000ULL && size <= 0xa0000000ULL - base)
					continue;
			}
			snprintf(name, sizeof(name), "xboot-abl-reserved-%d", i);
			dst = fdt_path_offset(control, "/reserved-memory");
			dst = fdt_add_subnode(control, dst, name);
			if (dst < 0)
				return dst;
			ret = fdt_setprop(control, dst, "reg", &reg[j], 16);
			if (!ret)
				ret = fdt_setprop(control, dst, "no-map", NULL, 0);
			if (ret)
				return ret;
		}
	}
	if (node != -FDT_ERR_NOTFOUND)
		return node;
	if (fdt_num_mem_rsv(firmware) > 128)
		return -FDT_ERR_BADVALUE;
	for (i = 0; i < fdt_num_mem_rsv(firmware); i++) {
		uint64_t address, bytes;
		ret = fdt_get_mem_rsv(firmware, i, &address, &bytes);
		if (ret || address > ~0ULL - bytes)
			return -FDT_ERR_BADVALUE;
		ret = fdt_add_mem_rsv(control, address, bytes);
		if (ret)
			return ret;
	}

	/* Use ABL's actual panel allocation, never a guessed framebuffer address. */
	symbols = fdt_path_offset(firmware, "/__symbols__");
	path = fdt_getprop(firmware, symbols, "cont_splash", &len);
	/* XeinOS / OP8 downstream names the same allocation cont_splash_memory. */
	if (!path && len == -FDT_ERR_NOTFOUND)
		path = fdt_getprop(firmware, symbols, "cont_splash_memory", &len);
	if (!path || len < 2 || len > 256 || path[len - 1] ||
	    (int)strlen(path) != len - 1)
		return -FDT_ERR_BADVALUE;
	node = fdt_path_offset(firmware, path);
	reg = fdt_getprop(firmware, node, "reg", &len);
	if (!reg || len != 16)
		return -FDT_ERR_BADVALUE;
	base = xb_rt_number(&reg[0], 8);
	size = xb_rt_number(&reg[1], 8);
	if (!base || !size || base > ~0ULL - size)
		return -FDT_ERR_BADVALUE;
	node = fdt_path_offset(control, "/chosen/framebuffer@9c000000");
	p = fdt_getprop(control, node, "width", &len);
	width = p && len == 4 ? xb_rt_number(p, len) : 0;
	p = fdt_getprop(control, node, "height", &len);
	height = p && len == 4 ? xb_rt_number(p, len) : 0;
	p = fdt_getprop(control, node, "stride", &len);
	stride = p && len == 4 ? xb_rt_number(p, len) : 0;
	if (width != 1080 || height != 2400 || stride < width * 4 || stride > 16384)
		return -FDT_ERR_BADVALUE;
	pixels = (unsigned long long)stride * height;
	if (size < pixels)
		return -FDT_ERR_BADVALUE;
	ret = fdt_setprop(control, node, "reg", reg, 16);
	if (ret)
		return ret;
	node = fdt_path_offset(control, "/reserved-memory/framebuffer@9c000000");
	return fdt_setprop(control, node, "reg", reg, 16);
}
#endif
