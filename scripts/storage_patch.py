#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Checked patch against the pinned Qualcomm UFS driver; host-only."""


def replace_one(source, anchor, replacement):
    if source.count(anchor) != 1:
        raise ValueError("pinned Qualcomm UFS anchor changed")
    return source.replace(anchor, replacement)


def patch_qcom_ufs(source):
    if "xboot_qcom_ufs_remove" in source:
        raise ValueError("Qualcomm UFS input is already patched")
    anchor = '#include "ufs-qcom.h"\n'
    source = replace_one(source, anchor, anchor + '''
#if IS_ENABLED(CONFIG_XBOOT_STORAGE)
#include <dm/devres.h>
#include <malloc.h>
#ifdef CONFIG_XBOOT_UFS_QCOM_RESTART_PROBE
static int xb_ufs_restart_pre_link(struct ufs_hba *hba);
#endif
#ifdef CONFIG_XBOOT_UFS_NOP_RESTART_PROBE
int xboot_ufs_verify_nop(struct ufs_hba *hba);
#endif
#include "xboot_ufs_stop.h"
#endif
''')
    anchor = "\t/* Reset UFS Host Controller and PHY */\n"
    source = replace_one(source, anchor, '''#if IS_ENABLED(CONFIG_XBOOT_STORAGE)
	/* Balance a previous HCE-enable retry before resetting its PHY. */
	if (!priv->generic_phy) {
		priv->generic_phy = devm_kzalloc(hba->dev, sizeof(phy), GFP_KERNEL);
		if (!priv->generic_phy)
			return -ENOMEM;
	}
	if (generic_phy_valid(priv->generic_phy)) {
		ret = generic_phy_power_off(priv->generic_phy);
		if (ret)
			return ret;
		ret = generic_phy_exit(priv->generic_phy);
		if (ret)
			return ret;
		memset(priv->generic_phy, 0, sizeof(phy));
	}
#endif
''' + anchor)
    anchor = "\tufs_qcom_select_unipro_mode(priv);\n"
    source = replace_one(source, anchor, '''#if IS_ENABLED(CONFIG_XBOOT_STORAGE)
	*priv->generic_phy = phy;
#endif
''' + anchor)
    anchor = "\t\tufs_qcom_power_up_sequence(hba);\n"
    source = replace_one(source, anchor, '''#if IS_ENABLED(CONFIG_XBOOT_STORAGE)
		err = ufs_qcom_power_up_sequence(hba);
		if (err)
			return err;
#else
''' + anchor + "#endif\n")
    anchor = "static const struct udevice_id ufs_qcom_ids[] = {\n"
    source = replace_one(source, anchor, '''#if IS_ENABLED(CONFIG_XBOOT_STORAGE)
#ifdef CONFIG_XBOOT_UFS_QCOM_RESTART_PROBE
static int xb_ufs_restart_pre_link(struct ufs_hba *hba)
{
	int ret = ufs_qcom_set_core_clk_ctrl(hba);

	if (ret)
		return ret;
	if (ufs_qcom_get_local_unipro_ver(hba) != UFS_UNIPRO_VER_1_41)
		return ufshcd_dme_set(hba, UIC_ARG_MIB(PA_LOCAL_TX_LCC_ENABLE), 0);
	return 0;
}
#endif

#ifdef CONFIG_XBOOT_UFS_POWER_HANDOFF
#include "xboot_ufs_handoff.h"
#endif

static int xboot_qcom_ufs_remove(struct udevice *dev)
{
	struct ufs_hba *hba = dev_get_uclass_priv(dev);
	struct ufs_qcom_priv *priv = dev_get_priv(dev);
	int ret = xb_ufs_stop(hba);

	if (ret)
		return ret;
#ifdef CONFIG_XBOOT_UFS_POWER_HANDOFF
	ret = xb_ufs_power_transfer(hba, priv);
	if (ret < 0)
		return ret;
	if (ret > 0) {
		/* HCE is confirmed off. Keep platform references, but no old DMA
		 * allocation or descriptor ownership crosses the boundary. */
		free(hba->ucdl);
		free(hba->utrdl);
		hba->ucdl = NULL;
		hba->utrdl = NULL;
		return 0;
	}
#endif
	ufs_qcom_dev_ref_clk_ctrl(hba, false);
	if (priv->generic_phy && generic_phy_valid(priv->generic_phy)) {
		ret = generic_phy_power_off(priv->generic_phy);
		if (ret)
			return ret;
		ret = generic_phy_exit(priv->generic_phy);
		if (ret)
			return ret;
		memset(priv->generic_phy, 0, sizeof(*priv->generic_phy));
	}
	ret = clk_release_bulk(&priv->clks);
	if (ret)
		return ret;
	priv->is_clks_enabled = false;
	free(hba->ucdl);
	free(hba->utrdl);
	hba->ucdl = NULL;
	hba->utrdl = NULL;
	return 0;
}
#endif

''' + anchor)
    anchor = '\t.probe\t\t= ufs_qcom_probe,\n'
    return replace_one(source, anchor, anchor + '''#if IS_ENABLED(CONFIG_XBOOT_STORAGE)
	.remove		= xboot_qcom_ufs_remove,
	.flags		= DM_FLAG_OS_PREPARE,
#endif
''')


def patch_ufs_nop_probe(source):
    """Opt-in reuse of the existing NOP transport; never calls SCSI or queries."""
    if "xboot_ufs_verify_nop" in source:
        raise ValueError("UFS core input is already patched")
    anchor = "/**\n * ufshcd_complete_dev_init() - checks device readiness\n */\n"
    return replace_one(source, anchor, '''
#ifdef CONFIG_XBOOT_UFS_NOP_RESTART_PROBE
int xboot_ufs_verify_nop(struct ufs_hba *hba);
int xboot_ufs_verify_nop(struct ufs_hba *hba)
{
	int ret;

	/* The original controller owner still holds all buffers and mappings.
	 * Only its single transfer descriptor is restarted; the task queue stays
	 * stopped. No new device owner, allocation, query, or SCSI path is entered. */
	if (!hba->utrdl || !hba->ucdl ||
	    ufshcd_readl(hba, REG_CONTROLLER_ENABLE) != 1 ||
	    (ufshcd_readl(hba, REG_CONTROLLER_STATUS) & 0x3f) != 0x0f ||
	    ufshcd_readl(hba, REG_INTERRUPT_ENABLE) ||
	    ufshcd_readl(hba, REG_INTERRUPT_STATUS) ||
	    ufshcd_readl(hba, REG_UTP_TRANSFER_REQ_LIST_RUN_STOP) ||
	    ufshcd_readl(hba, REG_UTP_TASK_REQ_LIST_RUN_STOP) ||
	    ufshcd_readl(hba, REG_UTP_TRANSFER_REQ_DOOR_BELL) ||
	    ufshcd_readl(hba, REG_UTP_TASK_REQ_DOOR_BELL))
		return -EIO;
	ufshcd_host_memory_configure(hba);
	ufshcd_writel(hba, lower_32_bits((dma_addr_t)hba->utrdl),
		      REG_UTP_TRANSFER_REQ_LIST_BASE_L);
	ufshcd_writel(hba, upper_32_bits((dma_addr_t)hba->utrdl),
		      REG_UTP_TRANSFER_REQ_LIST_BASE_H);
	wmb();
	ufshcd_writel(hba, 1, REG_UTP_TRANSFER_REQ_LIST_RUN_STOP);
	ret = ufshcd_exec_dev_cmd(hba, DEV_CMD_TYPE_NOP, NOP_OUT_TIMEOUT);
	/* Upstream accepts several response types. Require NOP IN and the exact
	 * expected LUN/tag here, after its existing completion/cache checks. */
	if (!ret && (hba->ucd_rsp_ptr->header.dword_0 !=
		     UPIU_HEADER_DWORD(UPIU_TRANSACTION_NOP_IN, 0, 0, TASK_TAG) ||
		     ufshcd_readl(hba, REG_UTP_TRANSFER_REQ_DOOR_BELL) ||
		     ufshcd_readl(hba, REG_UTP_TASK_REQ_DOOR_BELL) ||
		     ufshcd_readl(hba, REG_INTERRUPT_STATUS)))
		ret = -EIO;
	ufshcd_writel(hba, 0, REG_UTP_TRANSFER_REQ_LIST_RUN_STOP);
	printf("UFS restart NOP: status=%d response=%08x DB=%08x IS=%08x IE=%08x\\n",
	       ret, be32_to_cpu(hba->ucd_rsp_ptr->header.dword_0),
	       ufshcd_readl(hba, REG_UTP_TRANSFER_REQ_DOOR_BELL),
	       ufshcd_readl(hba, REG_INTERRUPT_STATUS),
	       ufshcd_readl(hba, REG_INTERRUPT_ENABLE));
	/* Caller always fully stops HCE before buffers can be released, including
	 * on timeout or uncertain completion. Never free/retry the request here. */
	return ret;
}
#endif

''' + anchor)
