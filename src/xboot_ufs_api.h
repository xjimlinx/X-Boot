/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef XBOOT_UFS_API_H
#define XBOOT_UFS_API_H
#define XB_UFS_CLAIM_CELLS 32
#ifdef CONFIG_XBOOT_UFS_POWER_HANDOFF
int xboot_ufs_fw_arm(void);
int xboot_ufs_fw_verified(void);
void xboot_ufs_fw_finish(void);
bool xboot_ufs_fw_active(void);
bool xboot_ufs_fw_wanted(void);
int xboot_ufs_fw_claim(u32 cells[XB_UFS_CLAIM_CELLS]);
#else
static inline int xboot_ufs_fw_arm(void) { return -ENOSYS; }
static inline int xboot_ufs_fw_verified(void) { return 0; }
static inline void xboot_ufs_fw_finish(void) { }
static inline bool xboot_ufs_fw_active(void) { return false; }
static inline bool xboot_ufs_fw_wanted(void) { return false; }
static inline int xboot_ufs_fw_claim(u32 cells[XB_UFS_CLAIM_CELLS])
{ (void)cells; return -ENOSYS; }
#endif
#endif
