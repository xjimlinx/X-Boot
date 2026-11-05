/* SPDX-License-Identifier: GPL-2.0-or-later */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uint32_t u32;
struct ufs_hba { void *mmio_base; };
struct ufs_qcom_priv { bool is_clks_enabled; void *generic_phy; };
static int generic_phy_valid(void *p) { return p != NULL; }
static unsigned int smmu[0xd0000 / 4], hc[0x3000 / 4], reads;
static unsigned int read_fake(unsigned long long a)
{
    assert(a % 4 == 0); reads++;
    if (a >= 0x1d84000 && a < 0x1d87000) return hc[(a - 0x1d84000) / 4];
    assert(a >= 0x15000000 && a < 0x150d0000);
    return smmu[(a - 0x15000000) / 4];
}
#define XB_UFS_POWER_READ(a) read_fake(a)
#define CONFIG_XBOOT_UFS_POWER_HANDOFF 1
#include "xboot_ufs_handoff.h"
static void init(void)
{
    memset(smmu, 0, sizeof(smmu)); memset(hc, 0, sizeof(hc));
    reads = 0; xb_ufs_owner = XB_UFS_NORMAL;
    hc[0xe4 / 4] = 0x40020000; hc[0x8 / 4] = 0x300; hc[0] = 0x1587031f;
    smmu[0x20 / 4] = 0x4c017e57; smmu[0x24 / 4] = 0x6000004a;
    smmu[(0x800 + 3 * 4) / 4] = 0x800000e0;
    smmu[(0xc00 + 3 * 4) / 4] = 3;
    smmu[(0x800 + 2 * 4) / 4] = 0x800004e0;
    smmu[(0xc00 + 2 * 4) / 4] = 2;
    for (unsigned int b = 2; b <= 3; b++) {
        smmu[(0x1000 + b * 4) / 4] = 0x1f000;
        smmu[((128 + b) * 4096) / 4] = 0xe0;
    }
}
int main(void)
{
    struct ufs_hba h = { (void *)(uintptr_t)0x1d84000 };
    struct ufs_qcom_priv p = { true, &h };
    OP8_UFS_HANDOFF s, broken;
    unsigned int cells[32];
    init(); assert(Op8UfsCapture(read_fake, &s) && reads > 170);
    for (unsigned int i = 0; i < 32; i++) {
        broken = s; broken.Cells[i] ^= 0x80000000;
        assert(!Op8UfsContractValid(&broken));
    }
    assert(Op8UfsContractEqual(&s, &s));
    init(); assert(!xboot_ufs_fw_active() && !xboot_ufs_fw_wanted());
    assert(xb_ufs_power_transfer(&h, &p) == 0 && reads == 0);
    assert(!xboot_ufs_fw_arm() && !xboot_ufs_fw_wanted());
    assert(xboot_ufs_fw_arm() == -EBUSY);
    xboot_ufs_fw_finish(); assert(xb_ufs_owner == XB_UFS_NORMAL);
    assert(!xboot_ufs_fw_arm() && !xboot_ufs_fw_verified());
    assert(xboot_ufs_fw_wanted() && !xboot_ufs_fw_active());
    assert(xb_ufs_power_transfer(&h, &p) == 1 && xboot_ufs_fw_active());
    assert(!xboot_ufs_fw_claim(cells) && !memcmp(cells, s.Cells, sizeof(cells)));
    xboot_ufs_fw_finish(); assert(xboot_ufs_fw_active()); /* Ownership can't be cancelled. */
    assert(xboot_ufs_fw_arm() == -EBUSY && xboot_ufs_fw_verified() == -EIO);
    init(); smmu[(0x800 + 4 * 4) / 4] = 0x800000e0;
    assert(!Op8UfsCapture(read_fake, &s));
    init(); smmu[(0x800 + 4 * 4) / 4] = 0x800100e0; /* broad alias */
    assert(!Op8UfsCapture(read_fake, &s));
    init(); smmu[((128 + 3) * 4096) / 4] |= 1; /* translating context */
    assert(!Op8UfsCapture(read_fake, &s));
    init(); smmu[(0xc00 + 3 * 4) / 4] = 255; /* out-of-range bank */
    assert(!Op8UfsCapture(read_fake, &s));
    init(); smmu[0x24 / 4] ^= 1;
    assert(!Op8UfsCapture(read_fake, &s) && reads == 5);
    init(); hc[0x34 / 4] = 1;
    assert(!xboot_ufs_fw_arm() && !xboot_ufs_fw_verified());
    assert(xb_ufs_power_transfer(&h, &p) == -EIO && !xboot_ufs_fw_active());
    xboot_ufs_fw_finish(); assert(xb_ufs_owner == XB_UFS_NORMAL);
    init(); hc[0x20 / 4] = 4; assert(!Op8UfsCapture(read_fake, &s));
    init(); p.is_clks_enabled = false;
    assert(!xboot_ufs_fw_arm() && !xboot_ufs_fw_verified());
    assert(xb_ufs_power_transfer(&h, &p) == -EIO && !reads);
    puts("PASS read-only contract, exact streams, stopped DMA and one-way power ownership");
}
