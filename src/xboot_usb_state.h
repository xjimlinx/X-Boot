/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef XBOOT_USB_STATE_H
#define XBOOT_USB_STATE_H
void xboot_usb_fw_mark(u32 code);
#if CONFIG_IS_ENABLED(USB_FUNCTION_ACM)
int xboot_usb_acm_last_stop(void);
int xboot_usb_acm_last_start(void);
void xboot_usb_acm_retry(void);
#else
static inline int xboot_usb_acm_last_stop(void) { return 0; }
static inline int xboot_usb_acm_last_start(void) { return 0; }
static inline void xboot_usb_acm_retry(void) { }
#endif
#if CONFIG_IS_ENABLED(USB_DWC3_GENERIC) && CONFIG_IS_ENABLED(CMD_XBOOT)
int xboot_usb_qscratch_state(bool restore);
int xboot_usb_fw_handoff_prepare(u32 claim[3]);
int xboot_usb_fw_handoff_verify(void);
bool xboot_usb_fw_handoff_active(void);
#else
static inline int xboot_usb_fw_handoff_prepare(u32 claim[3]) { (void)claim; return -ENOSYS; }
static inline int xboot_usb_fw_handoff_verify(void) { return -ENOSYS; }
static inline bool xboot_usb_fw_handoff_active(void) { return false; }
static inline int xboot_usb_qscratch_state(bool restore)
{
	(void)restore;
	return 0;
}
#endif
#if CONFIG_IS_ENABLED(PHY_QCOM_USB_SNPS_FEMTO_V2)
int xboot_usb_phy_last_stage(void);
int xboot_usb_phy_last_error(void);
#else
static inline int xboot_usb_phy_last_stage(void) { return 0; }
static inline int xboot_usb_phy_last_error(void) { return 0; }
#endif
#endif
