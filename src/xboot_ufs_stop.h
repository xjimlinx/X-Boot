/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef XBOOT_UFS_STOP_H
#define XBOOT_UFS_STOP_H

#ifdef CONFIG_XBOOT_UFS_SMMU_OBSERVE
#include "xboot_ufs_smmu_observe.h"
#endif

/*
 * UFSHCI legacy queues: disable interrupts/queues, reset HCE, then read back.
 * No descriptor or destination memory may be released until this succeeds.
 * Keep clocks/PHY available for readback; the next OS owns reinitialization.
 */
static int xb_ufs_stop(struct ufs_hba *hba)
{
	unsigned int tries;

#ifdef CONFIG_XBOOT_UFS_SMMU_OBSERVE
	xb_ufs_smmu_observe();
#endif
#ifdef CONFIG_XBOOT_UFS_OBSERVE
	/* Standard read-only status registers while clocks are still acquired. */
	printf("UFS pre-stop: CAP=%08x VER=%08x HCS=%08x HCE=%08x\n",
	       ufshcd_readl(hba, REG_CONTROLLER_CAPABILITIES),
	       ufshcd_readl(hba, REG_UFS_VERSION),
	       ufshcd_readl(hba, REG_CONTROLLER_STATUS),
	       ufshcd_readl(hba, REG_CONTROLLER_ENABLE));
	printf("UFS pre-stop: IE=%08x IS=%08x TRRS=%08x TRDB=%08x TMRRS=%08x TMDB=%08x\n",
	       ufshcd_readl(hba, REG_INTERRUPT_ENABLE),
	       ufshcd_readl(hba, REG_INTERRUPT_STATUS),
	       ufshcd_readl(hba, REG_UTP_TRANSFER_REQ_LIST_RUN_STOP),
	       ufshcd_readl(hba, REG_UTP_TRANSFER_REQ_DOOR_BELL),
	       ufshcd_readl(hba, REG_UTP_TASK_REQ_LIST_RUN_STOP),
	       ufshcd_readl(hba, REG_UTP_TASK_REQ_DOOR_BELL));
#endif
	ufshcd_writel(hba, 0, REG_INTERRUPT_ENABLE);
	ufshcd_writel(hba, 0, REG_UTP_TRANSFER_REQ_LIST_RUN_STOP);
	ufshcd_writel(hba, 0, REG_UTP_TASK_REQ_LIST_RUN_STOP);
	ufshcd_writel(hba, 0, REG_CONTROLLER_ENABLE);
	for (tries = 0; tries < 1000; tries++) {
		if (!ufshcd_readl(hba, REG_CONTROLLER_ENABLE) &&
		    !ufshcd_readl(hba, REG_INTERRUPT_ENABLE) &&
		    !ufshcd_readl(hba, REG_UTP_TRANSFER_REQ_LIST_RUN_STOP) &&
		    !ufshcd_readl(hba, REG_UTP_TASK_REQ_LIST_RUN_STOP) &&
		    !ufshcd_readl(hba, REG_UTP_TRANSFER_REQ_DOOR_BELL) &&
		    !ufshcd_readl(hba, REG_UTP_TASK_REQ_DOOR_BELL)) {
			ufshcd_writel(hba, ufshcd_readl(hba, REG_INTERRUPT_STATUS),
				      REG_INTERRUPT_STATUS);
			return 0;
		}
		udelay(10);
	}
	return -ETIMEDOUT;
}

#endif
