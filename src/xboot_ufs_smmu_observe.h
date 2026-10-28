/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef XBOOT_UFS_SMMU_OBSERVE_H
#define XBOOT_UFS_SMMU_OBSERVE_H
#ifndef XB_UFS_SMMU_READ
#include <asm/io.h>
#define XB_UFS_SMMU_READ(address) readl((void __iomem *)(address))
#endif

/* Read-only, sequential snapshot before SEC modifies the SMMU. No assumption
 * is made that an existing context is safe to preserve or use for DMA. */
static void xb_ufs_smmu_observe(void)
{
    const unsigned long base = 0x15000000UL, mapped = 0xd0000UL;
    const u32 ids[] = {0xe0, 0x4e0};
    u32 id0 = XB_UFS_SMMU_READ(base + 0x20), id1 = XB_UFS_SMMU_READ(base + 0x24);
    unsigned int groups = id0 & 255, banks = id1 & 255;
    unsigned int shift = id1 & 0x80000000u ? 16 : 12;
    unsigned int pages = 1u << (((id1 >> 28) & 7) + 1), target, i;
    printf("UFS SMMU pre-stop: ID0=%08x ID1=%08x groups=%u banks=%u pages=%u shift=%u\n",
           id0, id1, groups, banks, pages, shift);
    if (id0 == 0xffffffffu || id1 == 0xffffffffu || !groups || !banks) {
        puts("UFS SMMU: invalid identification; no stream scan\n");
        return;
    }
    for (target = 0; target < 2; ++target) {
        unsigned int matches = 0;
        for (i = 0; i < groups; ++i) {
            u32 smr = XB_UFS_SMMU_READ(base + 0x800 + i * 4);
            u32 mask, sid, s2cr, bank, type;
            unsigned long cbar_off, sctlr_off;
            if (!(smr & 0x80000000u)) continue;
            mask = (smr >> 16) & 0x7fff; sid = smr & 0x7fff;
            if ((sid & ~mask) != (ids[target] & ~mask)) continue;
            ++matches;
            s2cr = XB_UFS_SMMU_READ(base + 0xc00 + i * 4);
            type = (s2cr >> 16) & 3; bank = s2cr & 255;
            printf("UFS SMMU SID=%03x match=%u SMR=%08x S2CR=%08x\n", ids[target], i, smr, s2cr);
            cbar_off = (1UL << shift) + bank * 4UL;
            sctlr_off = ((unsigned long)pages + bank) << shift;
            if (type == 0 && bank < banks && cbar_off <= mapped - 4 && sctlr_off <= mapped - 4)
                printf("UFS SMMU bank=%u CBAR=%08x SCTLR=%08x\n", bank,
                       XB_UFS_SMMU_READ(base + cbar_off), XB_UFS_SMMU_READ(base + sctlr_off));
            else if (type == 0)
                printf("UFS SMMU bank=%u context outside diagnostic range\n", bank);
        }
        printf("UFS SMMU SID=%03x matches=%u\n", ids[target], matches);
    }
}
#endif
