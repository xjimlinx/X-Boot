/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Included by the pinned DWC3 gadget driver, not a second controller driver.
 * Follow Linux gadget_soft_disconnect: finish EP0, end active data transfers,
 * then stop while servicing events. Keep all request/event buffers allocated
 * until DEVCTRLHLT is observed. Ordinary gadget operation is unchanged.
 */
#if CONFIG_IS_ENABLED(CMD_XBOOT) && CONFIG_IS_ENABLED(USB_DWC3_GENERIC)
static int xboot_dwc3_drain_halt_events(struct dwc3 *dwc)
{
	/* Requests remain allocated. Acknowledge the retiring ring without
	 * callbacks that can resubmit EP0/data I/O or free ACM on disconnect.
	 * This context will never run again: teardown follows a proven halt.
	 */
	for (unsigned int i = 0; i < dwc->num_event_buffers; i++) {
		struct dwc3_event_buffer *evt = dwc->ev_buffs[i];
		u32 count = dwc3_readl(dwc->regs, DWC3_GEVNTCOUNT(i)) & DWC3_GEVNTCOUNT_MASK;

		if (!evt || !evt->length || count > evt->length || (count & 3))
			return -EIO;
		if (count) {
			evt->lpos = (evt->lpos + count) % evt->length;
			dwc3_writel(dwc->regs, DWC3_GEVNTCOUNT(i), count);
		}
		evt->count = 0;
		evt->flags &= ~DWC3_EVENT_PENDING;
	}
	return 0;
}

int xboot_dwc3_gadget_halt(struct dwc3 *dwc);
int xboot_dwc3_gadget_halt(struct dwc3 *dwc)
{
	u32 phy, saved, reg;
	int ret = -ETIMEDOUT;

	/* The caller has frozen ACM polling and request resubmission. */
	for (unsigned int i = 0; i < 50000; i++) {
		if (dwc->ep0state == EP0_SETUP_PHASE)
			break;
		dwc3_gadget_uboot_handle_interrupt(dwc);
		if (i == 49999)
			return -EBUSY; /* Do not abandon an unfinished control transfer. */
		udelay(10);
	}
	for (unsigned int ep = 2; ep < DWC3_ENDPOINTS_NUM; ep++) {
		struct dwc3_ep *dep = dwc->eps[ep];
		struct dwc3_gadget_ep_cmd_params params = { 0 };
		u32 cmd;

		if (!dep || !dep->resource_index)
			continue;
		cmd = DWC3_DEPCMD_ENDTRANSFER | DWC3_DEPCMD_HIPRI_FORCERM |
		      DWC3_DEPCMD_CMDIOC | DWC3_DEPCMD_PARAM(dep->resource_index);
		ret = dwc3_send_gadget_ep_cmd(dwc, ep, cmd, &params);
		if (ret)
			return ret; /* No giveback/free on uncertain DMA ownership. */
		dep->resource_index = 0;
		dep->flags &= ~DWC3_EP_BUSY;
		udelay(100); /* Same EndTransfer synchronization as pinned U-Boot. */
	}
	/* Linux also clears USB2 sleep/suspend bits around Run/Stop. */
	phy = dwc3_readl(dwc->regs, DWC3_GUSB2PHYCFG(0));
	saved = phy & (DWC3_GUSB2PHYCFG_SUSPHY | DWC3_GUSB2PHYCFG_ENBLSLPM);
	if (saved)
		dwc3_writel(dwc->regs, DWC3_GUSB2PHYCFG(0), phy & ~saved);
	reg = dwc3_readl(dwc->regs, DWC3_DCTL);
	reg &= ~(DWC3_DCTL_RUN_STOP | DWC3_DCTL_KEEP_CONNECT);
	dwc3_writel(dwc->regs, DWC3_DCTL, reg);
	ret = -ETIMEDOUT;
	for (unsigned int i = 0; i < 200000; i++) {
		/* A pending GEVNTCOUNT must be acknowledged before halt can finish.
		 * Retire events without reactivating the function during handoff.
		 */
		ret = xboot_dwc3_drain_halt_events(dwc);
		if (ret)
			break;
		if (dwc3_readl(dwc->regs, DWC3_DSTS) & DWC3_DSTS_DEVCTRLHLT) {
			ret = 0;
			dwc->pullups_connected = false;
			break;
		}
		ret = -ETIMEDOUT;
		udelay(10);
	}
	if (saved) {
		reg = dwc3_readl(dwc->regs, DWC3_GUSB2PHYCFG(0));
		dwc3_writel(dwc->regs, DWC3_GUSB2PHYCFG(0), reg | saved);
	}
	return ret;
}
#endif
