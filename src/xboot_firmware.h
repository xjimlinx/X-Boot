/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Dedicated opt-in firmware ABI; no Android/Linux selection state writes. */
#if CONFIG_IS_ENABLED(XBOOT_FIRMWARE)
#include <u-boot/sha256.h>
#include <u-boot/crc.h>

static int xb_fw_data(const void *fit, int node, const char *key,
		      const char *hash_key, const void **data, size_t *size)
{
	unsigned char digest[SHA256_SUM_LEN];
	const void *hash;
	int len, hash_len;
	*data = fdt_getprop(fit, node, key, &len);
	hash = fdt_getprop(fit, node, hash_key, &hash_len);
	if (!*data || len <= 0 || !hash || hash_len != sizeof(digest)) return -EINVAL;
	*size = len;
	sha256_csum_wd(*data, *size, digest, CHUNKSZ_SHA256);
	if (memcmp(hash, digest, sizeof(digest))) {
		printf("X-Boot firmware: %s SHA-256 verification failed\n", key);
		return -EBADMSG;
	}
	return 0;
}

static bool xb_fw_working_reserved(void)
{
	struct lmb *lmb = lmb_get();
	struct lmb_region *used = lmb->used_mem.data;
	int node = fdt_path_offset(gd->fdt_blob, "/reserved-memory/xboot-uefi-working@9f800000");
	int len;
	bool working = false, p0 = false;
	const void *reg = fdt_getprop(gd->fdt_blob, node, "reg", &len);
	if (!reg || len != 16 || get_unaligned_be64(reg) != 0x9f800000ULL ||
	    get_unaligned_be64((const char *)reg + 8) != 0x800000ULL ||
	    !fdt_getprop(gd->fdt_blob, node, "no-map", NULL)) return false;
	node = fdt_path_offset(gd->fdt_blob, "/reserved-memory/xboot-cpu-p0@a1e00000");
	reg = fdt_getprop(gd->fdt_blob, node, "reg", &len);
	if (!reg || len != 16 || get_unaligned_be64(reg) != 0xa1e00000ULL ||
	    get_unaligned_be64((const char *)reg + 8) != SZ_4K ||
	    fdt_getprop(gd->fdt_blob, node, "no-map", NULL)) return false;
	for (int i = 0; i < lmb->used_mem.count; i++) {
		if ((used[i].flags & LMB_NOMAP) && used[i].base <= 0x9f800000ULL &&
		    used[i].size >= 0x800000ULL &&
		    0x9f800000ULL - used[i].base <= used[i].size - 0x800000ULL) working = true;
		if (!(used[i].flags & LMB_NOMAP) && used[i].base <= 0xa1e00000ULL &&
		    used[i].size >= SZ_4K && 0xa1e00000ULL - used[i].base <= used[i].size - SZ_4K) p0 = true;
	}
	return working && p0;
}

static int xb_firmware(const void *fit, bool check_only)
{
	const void *image, *payload;
	size_t image_len, payload_len, dt_len = fdt_totalsize(gd->fdt_blob) + XB_FDT_PAD;
	phys_addr_t kernel = SZ_4G, rd = SZ_4G, dt = SZ_4G;
	bool kr = false, rr = false, dr = false;
	bool external = false;
	struct xb_storage_blob blob = { 0 };
	const char *format;
	char command[128];
	const char *keys[] = { "bootargs", "initrd_high", "fdt_high" };
	char *saved[3] = { NULL, NULL, NULL };
	ulong old_daif;
	int node = fdt_path_offset(fit, "/xboot-firmware"), ret = -EINVAL, chosen;
	const char *abi = xb_string(fit, node, "compatible");

	if (xb_reset_pending || !xb_storage_safe() || !abi ||
	    strcmp(abi, "xboot,uefi-arm64-v1") || !xb_fw_working_reserved()) {
		puts("X-Boot firmware: missing binding, early working reservation or safe controller state\n");
		return CMD_RET_FAILURE;
	}
	format = xb_string(fit, node, "payload-format");
	if (!format || (strcmp(format, "crc32-blob-v1") && strcmp(format, "fat32-v1")) ||
	    xb_fw_data(fit, node, "firmware", "firmware-sha256", &image, &image_len)) {
		puts("X-Boot firmware: unsupported format or invalid firmware hash\n");
		return CMD_RET_FAILURE;
	}
	if (image_len != SZ_4M ||
	    get_unaligned_le32((const char *)image + 56) != 0x644d5241 ||
	    get_unaligned_le64((const char *)image + 8) != 0x80000 ||
	    get_unaligned_le64((const char *)image + 16) != image_len ||
	    get_unaligned_le64((const char *)image + 24) != BIT(3) || dt_len > SZ_2M) {
		printf("X-Boot firmware: Image/header/DT bounds rejected (Image=%zx DT=%zx)\n", image_len, dt_len);
		return CMD_RET_FAILURE;
	}
	if (!strcmp(format, "fat32-v1")) {
		int store = fdt_subnode_offset(fit, node, "payload-store"), len;
		const unsigned char *digest = fdt_getprop(fit, store, "sha256", &len);
		if (store < 0 || !digest || len != 32 || fdt_getprop(fit, node, "payload", NULL)) {
			puts("X-Boot firmware: malformed external payload binding\n");
			return CMD_RET_FAILURE;
		}
		ret = xb_storage_load_blob(xb_string(fit, store, "partuuid"), xb_string(fit, store, "label"),
			xb_string(fit, store, "fsuuid"), xb_string(fit, store, "path"),
			xb_cell(fit, store, "size"), digest, &blob);
		if (ret) {
			printf("X-Boot firmware: external payload refused (%d); no handoff\n", ret);
			return CMD_RET_FAILURE;
		}
		external = true; payload = blob.data; payload_len = blob.size; rd = blob.addr;
	} else {
		if (xb_fw_data(fit, node, "payload", "payload-sha256", &payload, &payload_len) ||
		    payload_len < 64 || payload_len > SZ_4M) return CMD_RET_FAILURE;
	}
	puts("X-Boot firmware: explicit ARM64 firmware and payload hashes verified\n");
	if (check_only) { if (external) xb_storage_release_blob(&blob); return CMD_RET_SUCCESS; }
	if (lmb_alloc_mem(LMB_MEM_ALLOC_MAX, SZ_2M, &kernel, SZ_4M + SZ_2M, LMB_NONE)) goto fail;
	kr = true;
	if (!external) {
		if (lmb_alloc_mem(LMB_MEM_ALLOC_MAX, SZ_4K, &rd, ALIGN(payload_len, SZ_4K), LMB_NONE)) goto fail;
		rr = true;
	}
	if (lmb_alloc_mem(LMB_MEM_ALLOC_MAX, SZ_8K, &dt, dt_len, LMB_NONE)) goto fail;
	dr = true;
	if (rd < 0xc0000000ULL || dt < 0xc0000000ULL ||
	    !xb_ram(kernel, SZ_4M + SZ_2M) || !xb_ram(rd, ALIGN(payload_len, SZ_4K)) ||
	    !xb_ram(dt, dt_len)) goto fail;
	memcpy((void *)(kernel + 0x80000), image, image_len);
	if (!external) memcpy((void *)rd, payload, payload_len);
	if (fdt_open_into(gd->fdt_blob, (void *)dt, dt_len)) goto fail;
	chosen = fdt_path_offset((void *)dt, "/chosen");
	if (chosen < 0 ||
	    fdt_setprop_string((void *)dt, chosen, "xboot,firmware-abi", "uefi-arm64-v1") ||
	    fdt_setprop_string((void *)dt, chosen, "xboot,payload-format", format) ||
	    fdt_setprop_u32((void *)dt, chosen, "xboot,payload-crc32", crc32_wd(0, payload, payload_len, SZ_1M))) goto fail;
	for (int i = 0; i < ARRAY_SIZE(keys); i++) {
		const char *value = env_get(keys[i]);
		if (value && !(saved[i] = strdup(value))) goto fail;
	}
	/* Preserve the explicit owned staging addresses through standard booti. */
	if (env_set("bootargs", "") || env_set("initrd_high", "ffffffffffffffff") ||
	    env_set("fdt_high", "ffffffffffffffff")) goto restore;
	printf("X-Boot firmware: Image=%llx payload=%llx+%zx FDT=%llx\n", kernel + 0x80000, rd, payload_len, dt);
	ret = xb_usb_stop();
	if (ret) goto restore;
	snprintf(command, sizeof(command), "booti %llx %llx:%zx %llx", kernel + 0x80000, rd, payload_len, dt);
	asm volatile("mrs %0, daif\n\tmsr daifset, #0xf" : "=r" (old_daif) : : "memory");
	ret = run_command(command, 0);
	asm volatile("msr daif, %0" : : "r" (old_daif) : "memory");
restore:
	xb_usb_resume();
	for (int i = 0; i < ARRAY_SIZE(keys); i++) env_set(keys[i], saved[i]);
fail:
	for (int i = 0; i < ARRAY_SIZE(keys); i++) free(saved[i]);
	if (dr) lmb_free(dt, dt_len, LMB_NONE);
	if (rr) lmb_free(rd, ALIGN(payload_len, SZ_4K), LMB_NONE);
	if (kr) lmb_free(kernel, SZ_4M + SZ_2M, LMB_NONE);
	if (external) xb_storage_release_blob(&blob);
	printf("X-Boot firmware: handoff did not complete (%d); no partition changes\n", ret);
	return CMD_RET_FAILURE;
}
#endif
