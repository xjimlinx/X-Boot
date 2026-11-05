/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef XBOOT_UFS_HANDOFF_H
#define XBOOT_UFS_HANDOFF_H
#ifndef XB_UFS_POWER_READ
#include <asm/io.h>
#define XB_UFS_POWER_READ(address) readl((void __iomem *)(unsigned long)(address))
#endif
#include "xboot_ufs_api.h"
#include "xboot_ufs_contract.h"

enum xb_ufs_owner { XB_UFS_NORMAL, XB_UFS_ARMED, XB_UFS_TAKE, XB_UFS_HELD };
static enum xb_ufs_owner xb_ufs_owner;
static OP8_UFS_HANDOFF xb_ufs_claim;

int xboot_ufs_fw_arm(void)
{
    if (xb_ufs_owner != XB_UFS_NORMAL) return -EBUSY;
    xb_ufs_owner = XB_UFS_ARMED;
    return 0;
}
int xboot_ufs_fw_verified(void)
{
    if (xb_ufs_owner == XB_UFS_NORMAL) return 0;
    if (xb_ufs_owner != XB_UFS_ARMED) return -EIO;
    xb_ufs_owner = XB_UFS_TAKE;
    return 0;
}
void xboot_ufs_fw_finish(void)
{
    if (xb_ufs_owner != XB_UFS_HELD) xb_ufs_owner = XB_UFS_NORMAL;
}
bool xboot_ufs_fw_active(void) { return xb_ufs_owner == XB_UFS_HELD; }
bool xboot_ufs_fw_wanted(void) { return xb_ufs_owner == XB_UFS_TAKE; }
int xboot_ufs_fw_claim(u32 cells[OP8_UFS_CELLS])
{
    if (!cells || !xboot_ufs_fw_active() || !Op8UfsContractValid(&xb_ufs_claim)) return -EIO;
    memcpy(cells, xb_ufs_claim.Cells, sizeof(xb_ufs_claim));
    return 0;
}
static unsigned int xb_ufs_claim_read(unsigned long long address)
{
    return XB_UFS_POWER_READ(address);
}
static int xb_ufs_power_transfer(struct ufs_hba *hba, struct ufs_qcom_priv *priv)
{
    OP8_UFS_HANDOFF check;
    if (xb_ufs_owner != XB_UFS_TAKE) return 0;
    /* Only the actual OP8 device and still-owned platform references qualify.
     * Normal full stop already succeeded; old descriptors have no DMA owner. */
    if ((unsigned long)hba->mmio_base != 0x1d84000 || !priv->is_clks_enabled ||
        !priv->generic_phy || !generic_phy_valid(priv->generic_phy) ||
        !Op8UfsCapture(xb_ufs_claim_read, &xb_ufs_claim) ||
        !Op8UfsCapture(xb_ufs_claim_read, &check) ||
        !Op8UfsContractEqual(&xb_ufs_claim, &check)) return -EIO;
    xb_ufs_owner = XB_UFS_HELD;
    puts("XBOOT_UFS_POWER_HANDOFF_V1: HCE/queues stopped; retain owned PHY/clocks and exact streams\n");
    return 1;
}
#endif
