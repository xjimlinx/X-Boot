/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef XBOOT_UFS_STOP_H
#define XBOOT_UFS_STOP_H

#ifdef CONFIG_XBOOT_UFS_SMMU_OBSERVE
#include "xboot_ufs_smmu_observe.h"
#endif

#ifdef CONFIG_XBOOT_UFS_WARM_PROBE
/* Diagnostic only: queue stop followed by the ordinary full HCE shutdown.
 * Descriptors remain owned and allocated throughout this check. */
static int xb_ufs_warm_probe(struct ufs_hba *hba)
{
	unsigned int tries;
	if (!(ufshcd_readl(hba, REG_CONTROLLER_ENABLE) & 1))
		return -EIO;
	ufshcd_writel(hba, 0, REG_INTERRUPT_ENABLE);
	ufshcd_writel(hba, 0, REG_UTP_TRANSFER_REQ_LIST_RUN_STOP);
	ufshcd_writel(hba, 0, REG_UTP_TASK_REQ_LIST_RUN_STOP);
	for (tries = 0; tries < 1000; tries++) {
		if (!ufshcd_readl(hba, REG_INTERRUPT_ENABLE) &&
		    !ufshcd_readl(hba, REG_UTP_TRANSFER_REQ_LIST_RUN_STOP) &&
		    !ufshcd_readl(hba, REG_UTP_TASK_REQ_LIST_RUN_STOP) &&
		    !ufshcd_readl(hba, REG_UTP_TRANSFER_REQ_DOOR_BELL) &&
		    !ufshcd_readl(hba, REG_UTP_TASK_REQ_DOOR_BELL) &&
		    (ufshcd_readl(hba, REG_CONTROLLER_ENABLE) & 1)) {
			printf("UFS warm probe: stopped queues, HCE=%08x HCS=%08x\n",
			       ufshcd_readl(hba, REG_CONTROLLER_ENABLE),
			       ufshcd_readl(hba, REG_CONTROLLER_STATUS));
			return 0;
		}
		udelay(10);
	}
	puts("UFS warm probe: failed, attempting full shutdown\n");
	return -ETIMEDOUT;
}
#endif

/*
 * UFSHCI legacy queues: disable interrupts/queues, reset HCE, then read back.
 * No descriptor or destination memory may be released until this succeeds.
 * Keep clocks/PHY available for readback; the next OS owns reinitialization.
 */
static int xb_ufs_stop(struct ufs_hba *hba)
{
	unsigned int tries;
#ifdef CONFIG_XBOOT_UFS_WARM_PROBE
	int warm_status;
#endif

#ifdef CONFIG_XBOOT_UFS_SMMU_OBSERVE
	xb_ufs_smmu_observe();
#endif
#ifdef CONFIG_XBOOT_UFS_OBSERVE
	/* Standard read-only status registers while clocks are still acquired. */
	/* Qualcomm definitions from the pinned ufs-qcom.h. All offsets remain
	 * within the HC's DT range; do not dereference a guessed PHY offset. */
	printf("UFS QCOM pre-stop: HWVER=%08x SYS1CLK=%08x TXCLK=%08x CFG0=%08x CFG1=%08x CFG2=%08x\n",
	       ufshcd_readl(hba, 0xe4), ufshcd_readl(hba, 0xc0),
	       ufshcd_readl(hba, 0xc4), ufshcd_readl(hba, 0xd8),
	       ufshcd_readl(hba, 0xdc), ufshcd_readl(hba, 0xe0));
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
#ifdef CONFIG_XBOOT_UFS_WARM_PROBE
	warm_status = xb_ufs_warm_probe(hba);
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
#ifdef CONFIG_XBOOT_UFS_WARM_PROBE
			return warm_status;
#else
			return 0;
#endif
		}
		udelay(10);
	}
	return -ETIMEDOUT;
}

#endif
