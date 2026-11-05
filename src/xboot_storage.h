/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef XBOOT_STORAGE_H
#define XBOOT_STORAGE_H

#include <linux/types.h>
#include <linux/errno.h>
#include "xboot_ufs_api.h"

struct xb_storage_image {
	void *fit;
	phys_addr_t addr;
	size_t size, allocated;
};

struct xb_storage_blob {
	void *data;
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
int xb_storage_load_blob(const char *uuid, const char *label, const char *fsuuid,
			 const char *path, u64 size, const unsigned char *sha256,
			 struct xb_storage_blob *blob);
void xb_storage_release_blob(struct xb_storage_blob *blob);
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
static inline int xb_storage_load_blob(const char *uuid, const char *label, const char *fsuuid,
			 const char *path, u64 size, const unsigned char *sha256,
			 struct xb_storage_blob *blob) { return -ENOSYS; }
static inline void xb_storage_release_blob(struct xb_storage_blob *blob) { }
#endif

#ifdef CONFIG_XBOOT_STATE
struct xb_state_binding;
int xb_storage_state_io(const struct xb_state_binding *binding, unsigned char *data,
		       const unsigned char *next, int slot, u64 expected,
		       bool *writable);
#endif

#endif
