/* SPDX-License-Identifier: GPL-2.0-or-later */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uint32_t u32;
static u32 regs[0xd0000/4];
static unsigned reads;
static u32 mock_read(unsigned long address)
{
    assert(address >= 0x15000000 && address < 0x150d0000 && !(address & 3));
    ++reads; return regs[(address-0x15000000)/4];
}
#define XB_UFS_SMMU_READ(address) mock_read(address)
#include "xboot_ufs_smmu_observe.h"
int main(void)
{
    regs[0x20/4]=3; regs[0x24/4]=0x6000004a;
    regs[0x800/4]=0x800000e0; regs[0xc00/4]=6;
    regs[(0x800+4)/4]=0x800004e0; regs[(0xc00+4)/4]=0x10000;
    regs[(0x1000+6*4)/4]=0x10000; regs[(128+6)*4096/4]=0;
    xb_ufs_smmu_observe();
    assert(reads==12);
    memset(regs, 0, sizeof(regs)); reads=0;
    regs[0x20/4]=0xffffffffu; regs[0x24/4]=0xffffffffu;
    xb_ufs_smmu_observe();
    assert(reads==2);
    puts("PASS bounded UFS SMMU snapshot with fake MMIO only");
}
