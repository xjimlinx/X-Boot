/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef XBOOT_STORAGE_H
#define XBOOT_STORAGE_H

#include <linux/types.h>
#include <linux/errno.h>

struct xb_storage_image {
	void *fit;
	phys_addr_t addr;
	size_t size, allocated;
};

#if CONFIG_IS_ENABLED(XBOOT_STORAGE)
int xb_storage_load(const char *uuid, const char *role,
		    const char *label, const char *path,
		    struct xb_storage_image *image);
int xb_storage_close(void);
bool xb_storage_safe(void);
void xb_storage_release(struct xb_storage_image *image);
#else
static inline int xb_storage_load(const char *uuid, const char *role,
				 const char *label, const char *path,
				 struct xb_storage_image *image)
{
	return -ENOSYS;
}
static inline int xb_storage_close(void) { return 0; }
static inline bool xb_storage_safe(void) { return true; }
static inline void xb_storage_release(struct xb_storage_image *image) { }
#endif

#endif
