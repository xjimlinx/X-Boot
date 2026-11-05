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
#include <u-boot/sha256.h>
#if CONFIG_IS_ENABLED(FS_EXT4)
#include <ext4fs.h>
#endif
#include "xboot_storage.h"
#include "xboot_storage_bounds.h"
#ifdef CONFIG_XBOOT_STATE
#include <ext4fs.h>
#include <ext_common.h>
#include <memalign.h>
#include "xboot_state.h"
#include "xboot_state_extent.h"
#endif

static bool xb_storage_opened, xb_storage_poisoned;

bool xb_storage_safe(void)
{
	return !xb_storage_opened && !xb_storage_poisoned && !xboot_ufs_fw_active();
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
		/* Explicit power transfer must also bypass DM's automatic GDSC-off,
		 * which happens after the driver's remove callback. */
		ret = device_remove(dev, DM_REMOVE_NORMAL |
			(xboot_ufs_fw_wanted() ? DM_REMOVE_NO_PD : 0));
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

	if (xb_storage_poisoned || xb_storage_opened || xboot_ufs_fw_active())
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

void xb_storage_release_blob(struct xb_storage_blob *blob)
{
	/* A failed close may leave DMA active. Keep that allocation pinned. */
	if (!xb_storage_safe()) return;
	if (blob->allocated) {
		unmap_sysmem(blob->data);
		lmb_free(blob->addr, blob->allocated, LMB_NONE);
	}
	memset(blob, 0, sizeof(*blob));
}

int xb_storage_load_blob(const char *uuid, const char *label, const char *fsuuid,
			 const char *path, u64 size, const unsigned char *sha256,
			 struct xb_storage_blob *blob)
{
#if CONFIG_IS_ENABLED(FS_EXT4)
	struct blk_desc *desc = NULL;
	struct disk_partition part = { 0 };
	unsigned char digest[SHA256_SUM_LEN];
	char actual_uuid[37];
	loff_t actual_size = 0, read = 0;
	phys_addr_t address = SZ_4G;
	int ret, partnum = 0, close_ret;

	memset(blob, 0, sizeof(*blob));
	if (!xb_storage_uuid(uuid) || !xb_storage_uuid(fsuuid) || !label || !*label ||
	    strnlen(label, PART_NAME_LEN) == PART_NAME_LEN || !xb_storage_path(path) ||
	    strncmp(path, "/boot/xboot-store/windows-", strlen("/boot/xboot-store/windows-")) ||
	    !sha256 || size < 64 || size > 768ULL * 1024 * 1024) return -EINVAL;
	ret = xb_storage_open();
	if (ret) goto close;
	ret = xb_storage_find(uuid, label, &desc, &part, &partnum);
	if (ret) goto close;
	if (!desc || partnum <= 0) { ret = -ENODEV; goto close; }
	ret = fs_set_blk_dev_with_part(desc, partnum);
	if (ret) goto close;
	if (fs_get_type() != FS_TYPE_EXT || ext4fs_uuid(actual_uuid) || strcasecmp(actual_uuid, fsuuid)) {
		ret = -EINVAL; goto close;
	}
	ret = fs_size(path, &actual_size);
	fs_close();
	if (ret || actual_size < 0 || (u64)actual_size != size) { ret = ret ? ret : -EFBIG; goto close; }
	if (lmb_alloc_mem(LMB_MEM_ALLOC_MAX, SZ_4K, &address, ALIGN(size, SZ_4K), LMB_NONE)) {
		ret = -ENOMEM; goto close;
	}
	blob->addr = address; blob->size = size; blob->allocated = ALIGN(size, SZ_4K);
	blob->data = map_sysmem(address, blob->allocated);
	if (address < 0xc0000000ULL || address >= SZ_4G || blob->allocated > SZ_4G - address) {
		ret = -ENOMEM; goto close;
	}
	printf("X-Boot firmware: reading verified ext4 asset %s (%llu bytes)\n", path, size);
	ret = fs_set_blk_dev_with_part(desc, partnum);
	if (!ret) ret = fs_read(path, address, 0, size, &read);
	fs_close();
	if (ret || read < 0 || (u64)read != size) { ret = ret ? ret : -EIO; goto close; }
	sha256_csum_wd(blob->data, blob->size, digest, CHUNKSZ_SHA256);
	if (memcmp(digest, sha256, sizeof(digest))) { ret = -EBADMSG; goto close; }
	puts("X-Boot firmware: external payload SHA-256 verified\n");
	ret = xboot_ufs_fw_verified();
close:
	fs_close();
	if (ret) xboot_ufs_fw_finish(); /* Failed input cannot request power retention. */
	close_ret = xb_storage_close();
	xboot_ufs_fw_finish();
	if (close_ret) return close_ret; /* Retain buffers if DMA state is unknown. */
	if (ret) xb_storage_release_blob(blob);
	return ret;
#else
	return -ENOSYS;
#endif
}

#ifdef CONFIG_XBOOT_STATE
/* Only an identified inactive file-data block reaches this write primitive. */
static int xb_state_write_block(struct blk_desc *desc, lbaint_t lba,
				const void *buffer)
{
	ALLOC_CACHE_ALIGN_BUFFER(struct scsi_cmd, cmd, 1);
	unsigned int sectors = XB_STATE_SLOT / desc->blksz;
	int ret;

	if (IS_ENABLED(CONFIG_XBOOT_QEMU_TEST)) {
		/* Fixture disks use cache=directsync. This is not a phone flush test. */
		return blk_dwrite(desc, lba, sectors, buffer) == sectors ? 0 : -EIO;
	}
	if (lba > UINT32_MAX || sectors > UINT32_MAX - lba || !desc->bdev ||
	    !desc->bdev->parent) return -EINVAL;
	memset(cmd, 0, sizeof(*cmd));
	cmd->target = desc->target; cmd->lun = desc->lun;
	cmd->cmd[0] = SCSI_WRITE10;
	cmd->cmd[2] = lba >> 24; cmd->cmd[3] = lba >> 16;
	cmd->cmd[4] = lba >> 8; cmd->cmd[5] = lba;
	cmd->cmd[7] = sectors >> 8; cmd->cmd[8] = sectors;
	cmd->cmdlen = 10; cmd->datalen = XB_STATE_SLOT;
	cmd->pdata = (unsigned char *)buffer; cmd->dma_dir = DMA_TO_DEVICE;
	ret = scsi_exec(desc->bdev->parent, cmd);
	if (ret) return ret;
	/* An explicit no-data flush is required and its failure is propagated.
	 * The pinned generic scsi_write reports its flush error only by printk.
	 */
	memset(cmd, 0, sizeof(*cmd));
	cmd->target = desc->target; cmd->lun = desc->lun;
	cmd->cmd[0] = SCSI_SYNC_CACHE; cmd->cmdlen = 10;
	cmd->pdata = (unsigned char *)buffer; cmd->dma_dir = DMA_NONE;
	return scsi_exec(desc->bdev->parent, cmd);
}

static int xb_state_file_io(const struct xb_state_binding *binding,
			    struct blk_desc *desc, const struct disk_partition *part,
			    int partnum, unsigned char *data, const unsigned char *next,
			    int slot, u64 expected, bool *writable)
{
	struct xb_state_values values;
	uint64_t blocks[2], fs_blocks, sequence, next_sequence;
	lbaint_t lba[2];
	unsigned int sectors, i;
	loff_t size = 0;
	int active, ret;

	if (desc->blksz != 512 && desc->blksz != 4096) return -EINVAL;
	sectors = XB_STATE_SLOT / desc->blksz;
	if (part->start >= desc->lba || part->size > desc->lba - part->start) return -EINVAL;
	ret = fs_set_blk_dev_with_part(desc, partnum);
	if (ret) return ret;
	if (fs_get_type() != FS_TYPE_EXT || !ext4fs_root ||
	    ext4fs_open(binding->path, &size) || size != XB_STATE_BYTES ||
	    !ext4fs_file || ext4fs_file->ino <= 0 ||
	    (u32)ext4fs_file->ino != binding->inode ||
	    le32_to_cpu(ext4fs_root->sblock.log2_block_size) != 2) return -EINVAL;
	fs_blocks = le32_to_cpu(ext4fs_root->sblock.total_blocks) |
		    (u64)le32_to_cpu(ext4fs_root->sblock.total_blocks_high) << 32;
	if (fs_blocks > part->size / sectors ||
	    !xb_state_extents((const uint8_t *)&ext4fs_file->inode, fs_blocks, blocks)) return -EINVAL;
	*writable = le16_to_cpu(ext4fs_root->sblock.fs_state) == 1 &&
		    !(le32_to_cpu(ext4fs_root->sblock.feature_incompat) & 4) &&
		    !(le32_to_cpu(ext4fs_root->sblock.feature_ro_compat) & 0x10000);
	for (i = 0; i < 2; i++) lba[i] = part->start + blocks[i] * sectors;
	fs_close(); /* No metadata operation follows discovery. */
	blkcache_invalidate(desc->uclass_id, desc->devnum);
	for (i = 0; i < 2; i++)
		if (blk_dread(desc, lba[i], sectors, data + i * XB_STATE_SLOT) != sectors) return -EIO;
	active = xb_state_choose(data, binding->id, &values, &sequence);
	if (active < 0) return -EINVAL;
	if (!next) return 0;
	if (!*writable) return -EROFS;
	if (sequence != expected) return -ESTALE;
	if (expected == UINT64_MAX || slot != 1 - active ||
	    !xb_state_owned(data + slot * XB_STATE_SLOT, binding->id, slot) ||
	    !xb_state_decode(next, binding->id, slot, &values, &next_sequence) ||
	    next_sequence != expected + 1) return -EINVAL;
	memcpy(data + XB_STATE_BYTES, next, XB_STATE_SLOT);
	ret = xb_state_write_block(desc, lba[slot], data + XB_STATE_BYTES);
	if (ret) return ret;
	blkcache_invalidate(desc->uclass_id, desc->devnum);
	if (blk_dread(desc, lba[slot], sectors, data + slot * XB_STATE_SLOT) != sectors ||
	    memcmp(data + slot * XB_STATE_SLOT, next, XB_STATE_SLOT)) return -EIO;
	if (blk_dread(desc, lba[active], sectors, data + XB_STATE_BYTES) != sectors ||
	    memcmp(data + active * XB_STATE_SLOT, data + XB_STATE_BYTES, XB_STATE_SLOT)) return -EIO;
	printf("X-Boot settings: saved generation %llu; peer unchanged\n", (u64)next_sequence);
	return 0;
}

int xb_storage_state_io(const struct xb_state_binding *binding, unsigned char *data,
		       const unsigned char *next, int slot, u64 expected, bool *writable)
{
	struct xb_storage_image image = { 0 };
	struct blk_desc *desc = NULL;
	struct disk_partition part = { 0 };
	phys_addr_t addr = SZ_4G;
	int partnum = 0, ret, close_ret;

	*writable = false;
	if (!xb_storage_uuid(binding->uuid) || !binding->label || !*binding->label ||
	    strnlen(binding->label, PART_NAME_LEN) == PART_NAME_LEN ||
	    !xb_storage_path(binding->path) || !binding->inode) return -EINVAL;
	ret = xb_storage_open();
	if (!ret) ret = xb_storage_find(binding->uuid, binding->label, &desc, &part, &partnum);
	if (!ret && (!desc || partnum <= 0)) ret = -ENODEV;
	if (!ret && lmb_alloc_mem(LMB_MEM_ALLOC_MAX, SZ_4K, &addr,
				 3 * XB_STATE_SLOT, LMB_NOOVERWRITE)) ret = -ENOMEM;
	if (!ret) {
		image.addr = addr; image.allocated = 3 * XB_STATE_SLOT;
		image.fit = map_sysmem(addr, image.allocated);
		ret = xb_state_file_io(binding, desc, &part, partnum, image.fit,
				      next, slot, expected, writable);
	}
	fs_close();
	close_ret = xb_storage_close();
	if (close_ret) return close_ret; /* retain possible DMA references */
	if (!ret) memcpy(data, image.fit, XB_STATE_BYTES);
	xb_storage_release(&image);
	return ret;
}
#endif
