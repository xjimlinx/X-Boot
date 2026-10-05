/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef XBOOT_DDR_H
#define XBOOT_DDR_H
/* ABL supplies this runtime property; downstream devbw depends on it. */
static inline int xb_copy_ddr_type(void *target, const void *source)
{
	int len, dst;
	const void *value = fdt_getprop(source, fdt_path_offset(source, "/memory"),
				      "ddr_device_type", &len);
	if (!value)
		return len == -FDT_ERR_NOTFOUND ? 0 : len;
	if (len != 4)
		return -FDT_ERR_BADVALUE;
	dst = fdt_path_offset(target, "/memory");
	return dst < 0 ? dst : fdt_setprop(target, dst, "ddr_device_type", value, len);
}
#endif
