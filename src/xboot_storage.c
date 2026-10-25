// SPDX-License-Identifier: GPL-2.0-or-later
/* Explicitly bound, read-only raw/file FIT stores. No write API. */
#include <blk.h>
#include <dm.h>
#include <dm/device-internal.h>
#include <dm/uclass.h>
#include <dm/uclass-internal.h>
#include <image.h>
#include <fs.h>
#include <lmb.h>
#include <mapmem.h>
#include <part.h>
#include <scsi.h>
#include <virtio.h>
#include <linux/sizes.h>
#include "xboot_storage.h"
#include "xboot_storage_bounds.h"

static bool xb_storage_opened, xb_storage_poisoned;

bool xb_storage_safe(void)
{
	return !xb_storage_opened && !xb_storage_poisoned;
}

/* A failed probe/removal has unknown DMA state: never permit an OS handoff. */
int xb_storage_close(void)
{
	struct udevice *dev;
	int ret, error = 0;
	enum uclass_id cls = IS_ENABLED(CONFIG_XBOOT_QEMU_TEST) ?
		UCLASS_VIRTIO : UCLASS_UFS;

	if (!xb_storage_opened)
		return xb_storage_poisoned ? -EIO : 0;
	for (uclass_find_first_device(cls, &dev); dev;
	     uclass_find_next_device(&dev)) {
		if (!device_active(dev))
			continue;
		/* A no-op removal cannot establish controller quiescence. */
		if (!IS_ENABLED(CONFIG_XBOOT_QEMU_TEST) && !dev->driver->remove) {
			error = -ENOSYS;
			continue;
		}
		puts("X-Boot storage: stopping controller\n");
		ret = device_remove(dev, DM_REMOVE_NORMAL);
		printf("X-Boot storage: controller stop result=%d\n", ret);
		if (!ret && IS_ENABLED(CONFIG_XBOOT_QEMU_TEST))
			ret = device_chld_unbind(dev, NULL);
		if (ret)
			error = ret;
	}
	if (error)
		xb_storage_poisoned = true;
	xb_storage_opened = false;
	return xb_storage_poisoned ? -EIO : 0;
}

static int xb_storage_open(void)
{
	struct udevice *dev, *scsi;
	int ret;

	if (xb_storage_poisoned || xb_storage_opened)
		return -EIO;
	xb_storage_opened = true;
	if (IS_ENABLED(CONFIG_XBOOT_QEMU_TEST)) {
		ret = virtio_init();
		if (ret)
			xb_storage_poisoned = true;
		return ret;
	}
	/* Probe only UFS-backed SCSI, never USB/MMC/network boot media. */
	for (uclass_find_first_device(UCLASS_UFS, &dev); dev;
	     uclass_find_next_device(&dev)) {
		if (!dev->driver->remove)
			return -ENOSYS;
		printf("X-Boot storage: probing UFS %s\n", dev->name);
		ret = device_probe(dev);
		if (ret) {
			xb_storage_poisoned = true;
			return ret;
		}
		device_find_first_child(dev, &scsi);
		if (!scsi || device_get_uclass_id(scsi) != UCLASS_SCSI)
			return -ENODEV;
		/* A previous close removes children but leaves their bindings. */
		ret = device_chld_unbind(scsi, NULL);
		if (ret)
			return ret;
		ret = scsi_scan_dev(scsi, false);
		if (ret)
			return ret;
		puts("X-Boot storage: UFS SCSI enumeration complete\n");
	}
	return 0;
}

/* Full scan detects duplicate UUIDs, including duplicates on the same disk. */
static int xb_storage_find(const char *uuid, const char *label,
			   struct blk_desc **found, struct disk_partition *part,
			   int *partnum)
{
	struct udevice *dev;
	struct blk_desc *desc;
	struct disk_partition candidate;
	int ret, index, matches = 0;
	enum uclass_id cls = IS_ENABLED(CONFIG_XBOOT_QEMU_TEST) ?
		UCLASS_VIRTIO : UCLASS_SCSI;

	for (ret = blk_first_device(cls, &dev); !ret;
	     ret = blk_next_device(&dev)) {
		desc = dev_get_uclass_plat(dev);
		if (!IS_ENABLED(CONFIG_XBOOT_QEMU_TEST) &&
		    (!dev->parent || !dev->parent->parent ||
		     device_get_uclass_id(dev->parent->parent) != UCLASS_UFS))
			continue;
		for (index = 1; index <= CONFIG_EFI_PARTITION_ENTRIES_NUMBERS; index++) {
			if (part_get_info_by_type(desc, index, PART_TYPE_EFI, &candidate))
				continue;
			if (strcasecmp(uuid, disk_partition_uuid(&candidate)))
				continue;
			if (++matches > 1)
				return -EINVAL;
			if (strcmp((char *)candidate.name, label)) {
				printf("X-Boot storage: UUID found but label mismatch (expected %s, got %s)\n",
				       label, candidate.name);
				return -EINVAL;
			}
			*found = desc;
			*part = candidate;
			*partnum = index;
		}
	}
	if (ret != -ENODEV)
		return ret;
	return matches == 1 ? 0 : -ENOENT;
}

static int xb_storage_file(struct blk_desc *desc, int partnum,
			   const char *path, struct xb_storage_image *image)
{
	loff_t size = 0, actual = 0;
	phys_addr_t addr = SZ_4G;
	int ret;

	ret = fs_set_blk_dev_with_part(desc, partnum);
	if (ret)
		return ret;
	ret = fs_size(path, &size); /* fs_size closes the filesystem. */
	fs_close();
	if (ret || size < sizeof(struct fdt_header) || size > XB_STORAGE_MAX)
		return ret ? ret : -E2BIG;
	if (lmb_alloc_mem(LMB_MEM_ALLOC_MAX, SZ_4K, &addr,
			  ALIGN(size, SZ_4K), LMB_NOOVERWRITE))
		return -ENOMEM;
	image->addr = addr;
	image->size = size;
	image->allocated = ALIGN(size, SZ_4K);
	image->fit = map_sysmem(addr, image->allocated);
	/* Re-select explicitly: FS APIs own their short-lived global context. */
	ret = fs_set_blk_dev_with_part(desc, partnum);
	if (!ret)
		ret = fs_read(path, addr, 0, size, &actual);
	fs_close();
	if (ret || actual != size)
		return ret ? ret : -EIO;
	if (fdt_check_full(image->fit, size) || fdt_totalsize(image->fit) != size ||
	    fit_check_format(image->fit, size))
		return -EINVAL;
	printf("X-Boot storage: read FIT file %s (%lld bytes)\n", path, size);
	return 0;
}

int xb_storage_load(const char *uuid, const char *role,
		    const char *label, const char *path,
		    struct xb_storage_image *image)
{
	struct blk_desc *desc = NULL;
	struct disk_partition part = { 0 };
	unsigned long blocks, size;
	phys_addr_t addr = SZ_4G;
	struct fdt_header header;
	char raw_label[PART_NAME_LEN];
	int ret, partnum = 0;

	memset(image, 0, sizeof(*image));
	if (!xb_storage_uuid(uuid) ||
	    (strcmp(role, "android") && strcmp(role, "linux")))
		return -EINVAL;
	if (path) {
		if (!xb_storage_path(path) || !label || !*label ||
		    strnlen(label, PART_NAME_LEN) == PART_NAME_LEN)
			return -EINVAL;
	} else {
		if (label)
			return -EINVAL;
		snprintf(raw_label, sizeof(raw_label), "xboot_%s", role);
		label = raw_label;
	}
	ret = xb_storage_open();
	if (ret)
		return ret;
	ret = xb_storage_find(uuid, label, &desc, &part, &partnum);
	if (ret)
		return ret;
	if (!desc || partnum <= 0)
		return -ENODEV;
	if (path)
		return xb_storage_file(desc, partnum, path, image);
	if (!xb_storage_extent(desc->lba, part.start, part.size,
			       desc->blksz, sizeof(header), &blocks))
		return -EINVAL;
	/* One owned, DMA-aligned block first; no allocation from untrusted size. */
	if (lmb_alloc_mem(LMB_MEM_ALLOC_MAX, SZ_4K, &addr,
			  desc->blksz, LMB_NOOVERWRITE))
		return -ENOMEM;
	image->addr = addr;
	image->allocated = desc->blksz;
	image->fit = map_sysmem(addr, image->allocated);
	if (blk_dread(desc, part.start, 1, image->fit) != 1)
		return -EIO;
	memcpy(&header, image->fit, sizeof(header));
	if (fdt_check_header(&header))
		return -EINVAL;
	size = fdt_totalsize(&header);
	if (!xb_storage_extent(desc->lba, part.start, part.size,
			       desc->blksz, size, &blocks))
		return -E2BIG;
	/* The first read completed synchronously; its buffer can be reused. */
	xb_storage_release(image);
	addr = SZ_4G;
	if (lmb_alloc_mem(LMB_MEM_ALLOC_MAX, SZ_4K, &addr,
			  blocks * desc->blksz, LMB_NOOVERWRITE))
		return -ENOMEM;
	image->addr = addr;
	image->size = size;
	image->allocated = blocks * desc->blksz;
	image->fit = map_sysmem(addr, image->allocated);
	if (blk_dread(desc, part.start, blocks, image->fit) != blocks)
		return -EIO;
	if (memcmp(image->fit, &header, sizeof(header)) ||
	    fdt_check_full(image->fit, size) || fit_check_format(image->fit, size))
		return -EINVAL;
	return 0;
}

void xb_storage_release(struct xb_storage_image *image)
{
	/* Call only after a completed read or a successful controller close. */
	if (image->allocated) {
		unmap_sysmem(image->fit);
		lmb_free(image->addr, image->allocated, LMB_NOOVERWRITE);
	}
	memset(image, 0, sizeof(*image));
}
