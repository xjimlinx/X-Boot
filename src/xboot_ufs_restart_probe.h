/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef XBOOT_UFS_RESTART_PROBE_H
#define XBOOT_UFS_RESTART_PROBE_H

/* Opt-in link-only experiment, while the original driver still owns clocks,
 * PHY and descriptor allocations. Follows the standard HCE/UIC sequence in
 * pinned EDK II UfsEnableHostController/UfsExecUicCommands/UfsDeviceDetection.
 * Optional QCOM pre-link helpers and original-owner NOP DMA are separately
 * gated. No SCSI/query/media command or new DMA owner is established.
 * Caller must always run full stop, including after this function fails.
 */
static int xb_ufs_restart_idle(struct ufs_hba *hba)
{
	return !ufshcd_readl(hba, REG_INTERRUPT_ENABLE) &&
	       !ufshcd_readl(hba, REG_UTP_TRANSFER_REQ_LIST_RUN_STOP) &&
	       !ufshcd_readl(hba, REG_UTP_TASK_REQ_LIST_RUN_STOP) &&
	       !ufshcd_readl(hba, REG_UTP_TRANSFER_REQ_DOOR_BELL) &&
	       !ufshcd_readl(hba, REG_UTP_TASK_REQ_DOOR_BELL);
}

static int xb_ufs_restart_wait(struct ufs_hba *hba, unsigned int reg,
			       unsigned int mask, unsigned int expected)
{
	unsigned int tries;
	/* Match the upstream EFI driver's three-second per-operation bound. */
	for (tries = 0; tries < 300000; tries++) {
		if ((ufshcd_readl(hba, reg) & mask) == expected)
			return 0;
		udelay(10);
	}
	return -ETIMEDOUT;
}

static void xb_ufs_restart_errors(struct ufs_hba *hba, unsigned int e[5])
{
	e[0] = ufshcd_readl(hba, REG_UIC_ERROR_CODE_PHY_ADAPTER_LAYER);
	e[1] = ufshcd_readl(hba, REG_UIC_ERROR_CODE_DATA_LINK_LAYER);
	e[2] = ufshcd_readl(hba, REG_UIC_ERROR_CODE_NETWORK_LAYER);
	e[3] = ufshcd_readl(hba, REG_UIC_ERROR_CODE_TRANSPORT_LAYER);
	e[4] = ufshcd_readl(hba, REG_UIC_ERROR_CODE_DME);
}

static int xb_ufs_generic_restart_probe(struct ufs_hba *hba)
{
	unsigned int phase = 0, status, result, errors[5] = { 0 };
	int errors_captured = 0;
	int ret = -EIO;

	/* Restrict this trial to the measured OP8 controller contract. */
	if (ufshcd_readl(hba, 0xe4) != 0x40020000 ||
	    ufshcd_readl(hba, REG_UFS_VERSION) != 0x300 ||
	    ufshcd_readl(hba, REG_CONTROLLER_CAPABILITIES) != 0x1587031f ||
	    ufshcd_readl(hba, REG_CONTROLLER_ENABLE) || !xb_ufs_restart_idle(hba))
		goto out;
	phase = 1;
	ufshcd_writel(hba, 1, REG_CONTROLLER_ENABLE);
	/* Avoid reading back our own HCE write during the 1->0->1 transition. */
	udelay(1000);
	ret = xb_ufs_restart_wait(hba, REG_CONTROLLER_ENABLE, 1, 1);
	if (ret)
		goto out;
	phase = 2;
	ret = -EIO;
	if (!xb_ufs_restart_idle(hba))
		goto out;
	ret = xb_ufs_restart_wait(hba, REG_CONTROLLER_STATUS, 8, 8);
	if (ret)
		goto out;
#ifdef CONFIG_XBOOT_UFS_QCOM_RESTART_PROBE
	/* Same upstream Qualcomm clock/LCC setup as the working OP8 probe.
	 * Errors are propagated individually rather than overwritten by LCC. */
	ret = xb_ufs_restart_pre_link(hba);
	printf("UFS generic restart: upstream QCOM pre-link status=%d\n", ret);
	if (ret)
		goto out;
#endif
	phase = 3;
	/* W1C stale command completion; interrupt delivery stays disabled. */
	ufshcd_writel(hba, 0x400, REG_INTERRUPT_STATUS);
	ufshcd_writel(hba, 0, REG_UIC_COMMAND_ARG_1);
	ufshcd_writel(hba, 0, REG_UIC_COMMAND_ARG_2);
	ufshcd_writel(hba, 0, REG_UIC_COMMAND_ARG_3);
	ufshcd_writel(hba, 0x16, REG_UIC_COMMAND); /* DME_LINK_STARTUP only */
	ret = xb_ufs_restart_wait(hba, REG_INTERRUPT_STATUS, 0x400, 0x400);
	if (ret)
		goto out;
	phase = 4;
	status = ufshcd_readl(hba, REG_INTERRUPT_STATUS);
	result = ufshcd_readl(hba, REG_UIC_COMMAND_ARG_2) & 0xff;
	xb_ufs_restart_errors(hba, errors);
	errors_captured = 1;
	/* No generic UIC-error bypass. Only the separate NOP experiment may
	 * continue from the exact measured LINERESET state, and it must obtain
	 * an actual matching response before declaring diagnostic success. */
	ret = -EIO;
#ifdef CONFIG_XBOOT_UFS_NOP_RESTART_PROBE
	if (status != 0x400 && !(status == 0x404 && errors[0] == 0x80000010 &&
	    !errors[1] && !errors[2] && !errors[3] && !errors[4]))
		goto out;
	if (status == 0x400 && (errors[0] || errors[1] || errors[2] || errors[3] || errors[4]))
		goto out;
#else
	if (status & 0x70884)
		goto out;
#endif
	if (result ||
	    !(ufshcd_readl(hba, REG_CONTROLLER_STATUS) & 1) ||
	    ufshcd_readl(hba, REG_CONTROLLER_ENABLE) != 1 ||
	    !xb_ufs_restart_idle(hba))
		goto out;
	phase = 5;
	ret = 0;
#ifdef CONFIG_XBOOT_UFS_NOP_RESTART_PROBE
	if (status == 0x404)
		puts("UFS restart: LINERESET recorded; require actual NOP response\n");
	ufshcd_writel(hba, status, REG_INTERRUPT_STATUS);
	ret = xboot_ufs_verify_nop(hba);
	if (ret)
		goto out;
	ret = -EIO;
	if (!xb_ufs_restart_idle(hba) ||
	    ufshcd_readl(hba, REG_CONTROLLER_ENABLE) != 1 ||
	    (ufshcd_readl(hba, REG_CONTROLLER_STATUS) & 0x3f) != 0x0f ||
	    ufshcd_readl(hba, REG_INTERRUPT_STATUS))
		goto out;
	phase = 6;
	ret = 0;
#endif
out:
	printf("UFS generic restart: phase=%u status=%d HCE=%08x HCS=%08x IS=%08x UIC-result=%08x\n",
	       phase, ret, ufshcd_readl(hba, REG_CONTROLLER_ENABLE),
	       ufshcd_readl(hba, REG_CONTROLLER_STATUS),
	       ufshcd_readl(hba, REG_INTERRUPT_STATUS),
	       ufshcd_readl(hba, REG_UIC_COMMAND_ARG_2));
	if (!errors_captured)
		xb_ufs_restart_errors(hba, errors);
	printf("UFS generic restart errors: PA=%08x DL=%08x N=%08x T=%08x DME=%08x\n",
	       errors[0], errors[1], errors[2], errors[3], errors[4]);
	return ret;
}

#endif
