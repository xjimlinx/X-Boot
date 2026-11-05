/* SPDX-License-Identifier: GPL-2.0-or-later */
#include <assert.h>
#include <errno.h>
#include <limits.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include "xboot_storage_bounds.h"

/* UFSHCI_REGISTERS */
struct ufs_hba { unsigned int regs[64]; };
static unsigned int delays, stuck, writes, vendor_reads;
static unsigned int ufshcd_readl(struct ufs_hba *hba, unsigned int reg)
{
	assert(reg % 4 == 0 && reg / 4 < 64);
	if (reg >= 0xc0) {
		assert(writes == 0 && hba->regs[REG_CONTROLLER_ENABLE / 4] == 1);
		vendor_reads++;
	}
	return hba->regs[reg / 4];
}
static void ufshcd_writel(struct ufs_hba *hba, unsigned int value, unsigned int reg)
{
	writes++;
	if (reg == stuck)
		return;
	hba->regs[reg / 4] = value;
	if (reg == REG_CONTROLLER_ENABLE && !value &&
	    stuck != REG_UTP_TRANSFER_REQ_DOOR_BELL) {
		hba->regs[REG_UTP_TRANSFER_REQ_DOOR_BELL / 4] = 0;
		hba->regs[REG_UTP_TASK_REQ_DOOR_BELL / 4] = 0;
	}
}
static void udelay(unsigned int us) { assert(us == 10); delays++; }
#include "xboot_ufs_stop.h"

static void stop_case(unsigned int fault)
{
	struct ufs_hba hba = {0};
	unsigned int regs[] = { REG_INTERRUPT_ENABLE, REG_CONTROLLER_ENABLE,
		REG_UTP_TRANSFER_REQ_LIST_RUN_STOP, REG_UTP_TASK_REQ_LIST_RUN_STOP,
		REG_UTP_TRANSFER_REQ_DOOR_BELL, REG_UTP_TASK_REQ_DOOR_BELL };
	size_t i;
	int ret;

	for (i = 0; i < sizeof(regs) / sizeof(regs[0]); i++)
		hba.regs[regs[i] / 4] = 1;
	stuck = fault;
	delays = writes = vendor_reads = 0;
	ret = xb_ufs_stop(&hba);
	assert(ret == (fault == UINT_MAX ? 0 : -ETIMEDOUT));
	assert(delays == (fault == UINT_MAX ? 0 : 1000));
	assert(writes == (fault == UINT_MAX ? 5 : 4));
#ifdef CONFIG_XBOOT_UFS_OBSERVE
	assert(vendor_reads == 6);
#else
	assert(vendor_reads == 0);
#endif
}

int main(void)
{
	unsigned long n = 0;
	assert(xb_storage_path("/boot/xboot-store/android.itb"));
	assert(xb_storage_path("/xboot/linux-1.2_3.itb"));
	assert(!xb_storage_path(NULL));
	assert(!xb_storage_path("relative.itb"));
	assert(!xb_storage_path("/"));
	assert(!xb_storage_path("/boot/"));
	assert(!xb_storage_path("/boot//file.itb"));
	assert(!xb_storage_path("/boot/./file.itb"));
	assert(!xb_storage_path("/boot/../file.itb"));
	assert(!xb_storage_path("/boot/file;reset"));
	assert(!xb_storage_path("/boot/file\n"));
	assert(xb_storage_uuid("01234567-89ab-CDEF-0123-456789abcdef"));
	assert(!xb_storage_uuid(NULL));
	assert(!xb_storage_uuid("01234567-89ab-cdef-0123-456789abcde"));
	assert(!xb_storage_uuid("01234567-89ab-cdef-0123-456789abcdef0"));
	assert(!xb_storage_uuid("01234567-89ab-cdef-0123-456789abcdeg"));
	assert(!xb_storage_uuid("01234567889ab-cdef-0123-456789abcdef"));
	assert(xb_storage_extent(10000, 2048, 512, 512, 513, &n) && n == 2);
	assert(xb_storage_extent(10000, 2048, 512, 4096, 4097, &n) && n == 2);
	assert(xb_storage_extent(10000, 2048, 1, 4096, 4096, &n) && n == 1);
	assert(!xb_storage_extent(10000, 2048, 1, 4096, 4097, &n));
	assert(!xb_storage_extent(10000, 2048, 9999, 4096, 40, &n));
	assert(!xb_storage_extent(10000, 10000, 1, 4096, 40, &n));
	assert(!xb_storage_extent(ULLONG_MAX, ULLONG_MAX - 1, 2, 4096, 40, &n));
	assert(!xb_storage_extent(10000, 2048, 512, 1024, 40, &n));
	assert(!xb_storage_extent(10000, 2048, 512, 0, 40, &n));
	assert(!xb_storage_extent(10000, 2048, 512, 4096, 39, &n));
	assert(!xb_storage_extent(1000000, 2048, 500000, 4096, XB_STORAGE_MAX + 1, &n));
	assert(!xb_storage_extent(10000, 2048, 0, 4096, 40, &n));
	stop_case(UINT_MAX);
	stop_case(REG_CONTROLLER_ENABLE);
	stop_case(REG_INTERRUPT_ENABLE);
	stop_case(REG_UTP_TRANSFER_REQ_LIST_RUN_STOP);
	stop_case(REG_UTP_TASK_REQ_LIST_RUN_STOP);
	stop_case(REG_UTP_TRANSFER_REQ_DOOR_BELL);
	puts("PASS storage bounds, UUID and bounded UFS quiescence/failure paths");
	return 0;
}
