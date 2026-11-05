/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Dedicated opt-in firmware ABI; no Android/Linux selection state writes. */
#if CONFIG_IS_ENABLED(XBOOT_FIRMWARE)
#include <u-boot/sha256.h>
#include <u-boot/crc.h>
#include <asm/cache.h>

/* Tiny opt-in ownership breadcrumb in the already owned display surface.
 * No allocation/probing, no invented physical mapping. Last hex code survives
 * an intentional diagnostic halt; UEFI's existing bars replace the top area.
 */
void xboot_usb_fw_mark(u32 code)
{
#if CONFIG_IS_ENABLED(VIDEO)
 struct udevice *dev;
 struct video_priv *v;
 static const u16 digit[16] = {0x7b6f,0x2492,0x73e7,0x73cf,0x5bc9,0x79cf,0x79ef,0x7249,0x7bef,0x7bcf,0x7bed,0x6bae,0x7927,0x6b6e,0x79e7,0x79e4};
 if (uclass_find_first_device(UCLASS_VIDEO, &dev) || !dev || !device_active(dev)) return;
 v = dev_get_uclass_priv(dev);
 if (!v || v->bpix != VIDEO_BPP32 || v->rot || v->xsize < 300 || v->ysize < 400 ||
     v->line_length < v->xsize * 4 || v->fb_size < (ulong)v->line_length * 400) return;
 for (int y = 0; y < 64; y++) {
  u32 *row = v->fb + (300 + y) * v->line_length;
  for (int x = 0; x < 256; x++) row[x] = 0xff004040;
 }
 for (int n = 0; n < 2; n++) {
  u16 bits = digit[(code >> (4 * (1 - n))) & 15];
  for (int y = 0; y < 5; y++) for (int x = 0; x < 3; x++) {
   if (!(bits & (1 << (14 - y * 3 - x)))) continue;
   for (int dy = 0; dy < 8; dy++) {
    u32 *row = v->fb + (312 + y * 8 + dy) * v->line_length;
    for (int dx = 0; dx < 8; dx++) row[16 + n * 40 + x * 8 + dx] = 0xffffffff;
   }
  }
 }
 flush_dcache_range((ulong)v->fb + 300 * v->line_length,
                    ALIGN((ulong)v->fb + 364 * v->line_length, ARCH_DMA_MINALIGN));
#endif
}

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
	const void *image, *payload, *ufs_nonce = NULL;
	size_t image_len, payload_len, dt_len = fdt_totalsize(gd->fdt_blob) + XB_FDT_PAD;
	phys_addr_t kernel = SZ_4G, rd = SZ_4G, dt = SZ_4G;
	bool kr = false, rr = false, dr = false;
	bool external = false;
	bool usb_handoff = false, ufs_handoff = false;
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
	{
		const char *ufs = xb_string(fit, node, "ufs-handoff");
		if (ufs && strcmp(ufs, "qcom-sm8250-ufs-power-v1")) return CMD_RET_FAILURE;
		ufs_handoff = ufs != NULL;
		if (ufs_handoff) {
			int size;
			unsigned int nonzero = 0;
			ufs_nonce = fdt_getprop(fit, node, "probe-nonce", &size);
			if (!ufs_nonce || size != 16) return CMD_RET_FAILURE;
			for (int i = 0; i < 16; i++) nonzero |= ((const unsigned char *)ufs_nonce)[i];
			if (!nonzero) return CMD_RET_FAILURE;
		}
		if (ufs_handoff && (!CONFIG_IS_ENABLED(XBOOT_UFS_POWER_HANDOFF) ||
		    !format || strcmp(format, "fat32-v1"))) return CMD_RET_FAILURE;
	}
	{
		const char *usb = xb_string(fit, node, "usb-handoff");
		if (usb && strcmp(usb, "qcom-sm8250-usb2-v1")) return CMD_RET_FAILURE;
		usb_handoff = usb != NULL;
	}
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
		if (ufs_handoff && !check_only && xboot_ufs_fw_arm()) return CMD_RET_FAILURE;
		ret = xb_storage_load_blob(xb_string(fit, store, "partuuid"), xb_string(fit, store, "label"),
			xb_string(fit, store, "fsuuid"), xb_string(fit, store, "path"),
			xb_cell(fit, store, "size"), digest, &blob);
		if (ret) {
			xboot_ufs_fw_finish();
			printf("X-Boot firmware: external payload refused (%d); no handoff\n", ret);
			if (xboot_ufs_fw_active()) goto restore;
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
	if (ufs_handoff) {
		u32 claim[XB_UFS_CLAIM_CELLS];
		fdt32_t cells[XB_UFS_CLAIM_CELLS];
		if (xboot_ufs_fw_claim(claim)) goto fail;
		for (int i = 0; i < XB_UFS_CLAIM_CELLS; i++) cells[i] = cpu_to_fdt32(claim[i]);
		if (fdt_setprop((void *)dt, chosen, "xboot,ufs-power-handoff", cells, sizeof(cells))) goto fail;
		if (fdt_setprop((void *)dt, chosen, "xboot,ufs-probe-nonce", ufs_nonce, 16)) goto fail;
	}
	for (int i = 0; i < ARRAY_SIZE(keys); i++) {
		const char *value = env_get(keys[i]);
		if (value && !(saved[i] = strdup(value))) goto fail;
	}
	/* Preserve the explicit owned staging addresses through standard booti. */
	if (env_set("bootargs", "") || env_set("initrd_high", "ffffffffffffffff") ||
	    env_set("fdt_high", "ffffffffffffffff")) goto restore;
	printf("X-Boot firmware: Image=%llx payload=%llx+%zx FDT=%llx\n", kernel + 0x80000, rd, payload_len, dt);
	if (usb_handoff) {
		u32 claim[3];
		fdt32_t data[8];
		puts("X-Boot firmware: preparing explicit USB2 resource ownership transfer\n");
		xboot_usb_fw_mark(0xA0);
		ret = xboot_usb_fw_handoff_prepare(claim);
		if (ret) {
			xboot_usb_fw_mark(0xE1);
			printf("X-Boot firmware: USB preparation failed (%d)\n", ret);
			goto restore;
		}
		xboot_usb_fw_mark(0xA3);
		data[0] = cpu_to_fdt32(1); data[1] = cpu_to_fdt32(7);
		data[2] = 0; data[3] = cpu_to_fdt32(0x0a600000);
		for (int i = 0; i < 3; i++) data[4+i] = cpu_to_fdt32(claim[i]);
		data[7] = 0;
		ret = fdt_setprop((void *)dt, chosen, "xboot,usb2-handoff", data, sizeof(data));
		if (ret) goto restore;
	}
	ret = xb_usb_stop();
	if (usb_handoff) xboot_usb_fw_mark(ret ? 0xE2 : 0xA4);
	if (ret) goto restore;
	if (usb_handoff && (ret = xboot_usb_fw_handoff_verify())) { xboot_usb_fw_mark(0xE3); goto restore; }
	if (usb_handoff) xboot_usb_fw_mark(0xA5);
	snprintf(command, sizeof(command), "booti %llx %llx:%zx %llx", kernel + 0x80000, rd, payload_len, dt);
	asm volatile("mrs %0, daif\n\tmsr daifset, #0xf" : "=r" (old_daif) : : "memory");
	ret = run_command(command, 0);
	asm volatile("msr daif, %0" : : "r" (old_daif) : "memory");
restore:
	if ((usb_handoff && xboot_usb_fw_handoff_active()) || xboot_ufs_fw_active()) {
		/* An uncertain/retained DMA context must not be freed or restarted.
		 * Reset explicitly instead of waiting for a watchdog crash export.
		 */
		puts("X-Boot firmware: retaining transferred resources; resetting after failed handoff\n");
		mdelay(1000);
		run_command("reset", 0);
		for (;;) asm volatile("wfe" ::: "memory"); /* Reset failure fallback. */
	}
	xb_usb_resume();
	for (int i = 0; i < ARRAY_SIZE(keys); i++) env_set(keys[i], saved[i]);
fail:
	/* Allocation/FDT failures may occur after the UFS power transfer too. */
	if (xboot_ufs_fw_active()) {
		puts("X-Boot firmware: retained UFS platform; reset required\n");
		run_command("reset", 0);
		for (;;) asm volatile("wfe" ::: "memory");
	}
	for (int i = 0; i < ARRAY_SIZE(keys); i++) free(saved[i]);
	if (dr) lmb_free(dt, dt_len, LMB_NONE);
	if (rr) lmb_free(rd, ALIGN(payload_len, SZ_4K), LMB_NONE);
	if (kr) lmb_free(kernel, SZ_4M + SZ_2M, LMB_NONE);
	if (external) xb_storage_release_blob(&blob);
	printf("X-Boot firmware: handoff did not complete (%d); no partition changes\n", ret);
	return CMD_RET_FAILURE;
}
#else
void xboot_usb_fw_mark(u32 code) { (void)code; }
#endif
