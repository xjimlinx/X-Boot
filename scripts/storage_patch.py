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
static int xboot_qcom_ufs_remove(struct udevice *dev)
{
	struct ufs_hba *hba = dev_get_uclass_priv(dev);
	struct ufs_qcom_priv *priv = dev_get_priv(dev);
	int ret = xb_ufs_stop(hba);

	if (ret)
		return ret;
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
